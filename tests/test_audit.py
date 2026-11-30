import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

from sedol_validation_claim_audit.audit import audit, claims, evidence, main, prose
from sedol_validation_claim_audit.phrases import SEDOLVALIDATION, NOSEDOLVALIDATION, GENERIC_NAMES, README_PROSE_BAN


class AuditTests(unittest.TestCase):
    def test_lists(self):
        for seq, count in ((SEDOLVALIDATION, 50), (NOSEDOLVALIDATION, 24), (GENERIC_NAMES, 24)):
            self.assertEqual(len(seq), count)
            self.assertEqual(len(set(seq)), count)
        self.assertFalse(set(SEDOLVALIDATION) & set(NOSEDOLVALIDATION))
        self.assertFalse(set(GENERIC_NAMES) & set(SEDOLVALIDATION + NOSEDOLVALIDATION))
        self.assertTrue(all(any(y in n for y in SEDOLVALIDATION) for n in NOSEDOLVALIDATION))
        self.assertEqual(set(README_PROSE_BAN), set(SEDOLVALIDATION + NOSEDOLVALIDATION))

    def test_claims(self):
        for phrase in SEDOLVALIDATION:
            with self.subTest(phrase=phrase): self.assertEqual(claims(phrase), (True, False))
        for phrase in NOSEDOLVALIDATION:
            with self.subTest(phrase=phrase): self.assertEqual(claims(phrase), (False, True))
        self.assertEqual(claims(prose('```\nvalidate sedol\n```\n`validate sedol`')), (True, False))
        self.assertEqual(claims(prose('~~~\nvalidate sedol\n~~~')), (False, False))

    def test_stdnum(self):
        cases = ['from stdnum.gb.sedol import validate\nvalidate(x)', 'from stdnum.gb.sedol import is_valid as v\nv(x)', 'import stdnum.gb.sedol\nstdnum.gb.sedol.validate(x)', 'import stdnum.gb.sedol as ss\nss.is_valid(x)', 'from stdnum.gb import sedol\nsedol.validate(x)', 'import stdnum.gb\nstdnum.gb.sedol.validate(x)', 'import stdnum\nstdnum.gb.sedol.is_valid(x)']
        for source in cases:
            with self.subTest(source=source): self.assertTrue(evidence(source))
        for source in ['validate(x)', 'obj.validate(x)', 'from stdnum.gb.sedol import validate\ndef validate(x): pass\nvalidate(x)', 'from stdnum.gb import sedol\nsedol = x\nsedol.validate(x)']:
            with self.subTest(source=source): self.assertFalse(evidence(source))
        if importlib.util.find_spec('stdnum') is None: return
        from stdnum.gb import sedol
        from stdnum.exceptions import InvalidFormat, InvalidLength, InvalidChecksum
        for value in ('0263494', 'B0YBKL9', 'b0ybkl9'): self.assertTrue(sedol.is_valid(value))
        for value in ('0263495', '1234567', 'ABCDEFG', '9999999', '', None, 1234567, b'0263494'): self.assertFalse(sedol.is_valid(value))
        for value in ('0263494', '026 3494', ' 0263494', '0263494 '): self.assertEqual(sedol.validate(value), '0263494')
        with self.assertRaises(InvalidFormat): sedol.validate('garbage!')
        for value in ('026349', '02634944', '0263494x'):
            with self.subTest(value=value), self.assertRaises(InvalidLength): sedol.validate(value)
        with self.assertRaises(InvalidChecksum): sedol.validate('0263495')
        self.assertEqual(sedol.calc_check_digit('026349'), '4')
        self.assertEqual(sedol.calc_check_digit('B0YBKL'), '9')

    def test_validators_and_generic(self):
        for source in ['import validators\nvalidators.sedol(x)', 'import validators as v\nv.sedol(x)', 'from validators import sedol as s\ns(x)', 'from validators.finance import sedol\nsedol(x)']:
            with self.subTest(source=source): self.assertTrue(evidence(source))
        for name in GENERIC_NAMES:
            for source in ('obj.' + name + '(x)', 'from helper import ' + name + ' as f\nf(x)', 'obj = factory()\nobj.' + name + '(x)'):
                with self.subTest(source=source): self.assertTrue(evidence(source))
            self.assertFalse(evidence('def ' + name + '(x): pass\nobj.' + name + '(x)'))
        for name in ('sedol', 'validate', 'is_valid', 'calc_check_digit', 'to_isin'):
            self.assertFalse(evidence(name + '(x)'))
            self.assertFalse(evidence('obj.' + name + '(x)'))
        if importlib.util.find_spec('validators') is None: return
        import validators
        for value in ('0263494', 'B0YBKL9'): self.assertIs(validators.sedol(value), True)
        for value in ('b0ybkl9', '0263495', 'garbage', '026349', '02634944'):
            result = validators.sedol(value)
            self.assertIsInstance(result, validators.ValidationError)
            self.assertFalse(bool(result))

    def test_not_evidence(self):
        cases = ['from stdnum.gb import sedol\nsedol.' + x + '(v)' for x in ('compact', 'clean', 'calc_check_digit', 'to_isin')]
        cases += ['re.' + x + '(p, v)' for x in ('match', 'search', 'fullmatch')]
        cases += ['idutils.' + x + '(v)' for x in ('is_pmid', 'is_handle', 'is_rfc3987_iri', 'is_email', 'is_url', 'is_urn', 'is_lsid')]
        cases += ['import stdnum.isin\nstdnum.isin.' + x + '(v)' for x in ('validate', 'is_valid', 'from_natid')]
        cases += ['import validators\nvalidators.isin(v)', 'stdnum.cusip.validate(v)', 'stdnum.figi.validate(v)', 'stdnum.isni.validate(v)', 'len(v) == 7', 'all(x.isdigit() for x in v)', 'lookup_sedol(v)', 'generate_sedol()', 'subprocess.run(["validate_sedol"])', '"obj.validate_sedol(v)"', '# obj.validate_sedol(v)', 'def broken(']
        for source in cases:
            with self.subTest(source=source): self.assertFalse(evidence(source))
        with tempfile.TemporaryDirectory() as d:
            p = Path(d); (p / 'README.md').write_text('validate sedol'); (p / 'a.py').write_text('import validators'); (p / 'b.py').write_text('validators.sedol(x)')
            self.assertFalse(audit(p)['production_evidence'])

    def test_cli(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d); (p / 'README.md').write_text('validate sedol')
            out = io.StringIO()
            with contextlib.redirect_stdout(out): self.assertEqual(main(['audit', d, '--json']), 2)
            self.assertEqual(json.loads(out.getvalue())['findings'][0]['severity'], 'HIGH')
            (p / 'test_x.py').write_text('obj.validate_sedol(x)')
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(['audit', d]), 0)
                self.assertEqual(main(['audit', d, '--fail-on', 'medium']), 2)
                self.assertEqual(main(['audit', str(p / 'missing')]), 1)
                self.assertEqual(main(['audit', d, '--ignore', 'README.md', '--ignore', 'test_x']), 0)
            (p / 'README.md').write_text('does not validate sedol'); (p / 'app.py').write_text('obj.validate_sedol(x)')
            with contextlib.redirect_stdout(io.StringIO()): self.assertEqual(main(['audit', d]), 2)
        root = Path(__file__).resolve().parents[1]
        self.assertEqual(audit(root)['findings'], [])
        text = (root / 'README.md').read_text(); plain = prose(text)
        for phrase in README_PROSE_BAN: self.assertNotIn(phrase, plain.lower())
        for token in ('sedol-validation-claim-audit', 'documented-sedol-validation-claim-false', 'documented-no-sedol-validation-claim-false'): self.assertNotIn(token, plain)
        self.assertNotIn('the phrase', text); self.assertNotIn('a tool that', text)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), self.assertRaises(SystemExit) as exc: main(['--version'])
        self.assertEqual(exc.exception.code, 0); self.assertEqual(output.getvalue().strip(), '0.1.0')


if __name__ == '__main__': unittest.main()
