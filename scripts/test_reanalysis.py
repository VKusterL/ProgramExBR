"""Regression checks for errors that changed the manuscript's interpretation."""
import importlib.util
from pathlib import Path
import unittest
from agreement import agreement_group, select_prediction_runs

spec = importlib.util.spec_from_file_location("audit", Path(__file__).with_name("21_audita_release.py"))
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class RegressionTests(unittest.TestCase):
    def test_strict_superset_is_not_unanimous(self):
        self.assertEqual(agreement_group({'a'}, [{'a'}, {'a','b'}]), 'maioria')
        self.assertEqual(agreement_group({'a','b'}, [{'a','b'}, {'a'}]), 'parcial')

    def test_single_vote_cannot_establish_unanimity(self):
        self.assertEqual(agreement_group({'a'}, [{'a'}]), 'unico_modelo')
        self.assertEqual(agreement_group({'a'}, [{'a'}, {'a'}]), 'unanime')
        self.assertEqual(agreement_group({'a'}, [{'a'}, {'b'}]), 'minoria')

    def test_distinct_prompts_are_not_merged(self):
        records = [{'model':'m','exercise_id':'x','prediction':p,'prompt_variant':v,'run':1}
                   for v,p in [('alternative',['b']),('primary',['a'])]]
        for rr in [records,list(reversed(records))]:
            predictions, sources = select_prediction_runs(rr, ['primary','alternative'])
            self.assertEqual(predictions['m']['x'], {'a'})
            self.assertEqual(sources[('m','x')], 'primary')

    def test_failures_remain_in_full_denominator(self):
        m = audit.stats([({'a'},{'a'}),({'a'},set())], ['a'])
        self.assertEqual(m['jaccard'], .5)
        self.assertAlmostEqual(m['f1_micro'], 2/3)
        self.assertEqual(m['card_pred'], .5)

    def test_cluster_bootstrap_keeps_dependence_and_pairing(self):
        pairs = [({'a'},{'a'}),({'a'},set()),({'b'},{'b'})]
        ic = audit.interval(pairs,['one','one','two'],other=pairs,draws=50)
        self.assertEqual(ic['clusters'],2)
        self.assertEqual((ic['low'],ic['high']),(0.,0.))

    def test_jaccard_is_not_dice(self):
        self.assertEqual(audit.jaccard({'a'},{'a','b'}), .5)

    def test_nearest_neighbor_fit_excludes_test_vocabulary(self):
        texts = {'a':'alpha beta','b':'alpha gamma','c':'unique unseen'}
        nn, vocab = audit.lexical_nearest_neighbor(texts,['a','b'],['c'])
        self.assertEqual(vocab,1)
        self.assertIsNone(nn['c']['neighbor'])


if __name__ == '__main__':
    unittest.main()
