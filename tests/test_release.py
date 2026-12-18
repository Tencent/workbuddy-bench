"""Offline regression tests. Only the layer subprocesses are simulated."""
import io
import json
import os
import runpy
import subprocess
import sys
import tarfile
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
cli = runpy.run_path(str(ROOT / 'deskeval'))


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.task = Path(temp.name)
        self.work = self.task / 'work'
        (self.task / 'instruction.md').write_text('Summarize the figures.')
        self.deck = self.task / 'slides.pptx'
        self.deck.write_bytes(b'fixture')

    def run_score(self, *options, pending=False):
        def simulate(cmd, **kwargs):
            script = Path(cmd[2])
            if script == ROOT / 'l1/evaluate.py':
                data = {'metrics': {'l1_constraints': {'status': 'complete', 'score': 0.8}}}
            elif script == ROOT / 'l2/evaluate.py':
                if not pending:
                    report = self.work / 'l2/report/deck.result.json'
                    report.parent.mkdir(parents=True, exist_ok=True)
                    report.write_text(json.dumps({'score': {
                        'measurement_status': 'complete', 'components': {'l2': 0.6},
                    }}))
                data = {}
            else:
                self.assertEqual(script, ROOT / 'l3/evaluate.py')
                data = {'l3': 90, 'deck_audience_fit': {'status': 'complete'}}
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(data))

        argv = ['deskeval', 'score', str(self.deck), '--task-dir', str(self.task),
                '--work', str(self.work), *options]
        with patch.dict(os.environ, {}, clear=True), patch.object(sys, 'argv', argv), \
                patch.object(subprocess, 'run', simulate), redirect_stdout(io.StringIO()):
            cli['score'](cli['parse']())
        return json.loads((self.work / 'result.json').read_text())

    def test_full_score(self):
        result = self.run_score()
        self.assertEqual(result['preset'], 'paper-192x12')
        self.assertAlmostEqual(result['total_100'], 77.5)
        self.assertEqual(result['layers']['l3']['score_100'], 90)

    def test_custom_weights_and_run_identity(self):
        result = self.run_score('--weights', '20', '20', '60')
        self.assertAlmostEqual(result['total_100'], 82)
        self.assertEqual(result['configuration']['weights'], {'l1': 0.2, 'l2': 0.2, 'l3': 0.6})
        self.assertIn('custom-weights', result['preset'])
        self.assertIn('Weight 0.60', (self.work / 'deck.report.html').read_text())
        card = (self.work / 'deck.scorecard.md').read_text()
        self.assertIn('L3 60.00%', card)
        self.assertIn('Overall score: 82.00', card)
        self.assertEqual(result, self.run_score('--weights', '1', '1', '3'))
        with self.assertRaisesRegex(ValueError, 'new --work'):
            self.run_score()

    def test_zero_weights_do_not_bypass_completion(self):
        options = ('--weights', '0', '0', '1')
        self.assertIsNone(self.run_score(*options, pending=True)['total_100'])
        self.assertEqual(self.run_score(*options)['total_100'], 90)

    def test_invalid_weights(self):
        for values in ('0 0 0', '1 -1 2', '1 nan 1', 'inf 1 1', '1 2'):
            with self.subTest(values=values), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.run_score('--weights', *values.split())
        self.assertFalse(self.work.exists())

    def test_l3_weight_independent_of_validation(self):
        from core.checks import CheckResult
        from core.scoring import L3Summary, score_deck

        for validated in (False, True):
            for weight in (0, 0.35, 0.6, 1):
                weights = {'l1': 1 - weight, 'l3': weight}
                with self.subTest(validated=validated, weight=weight), \
                        patch('core.framework.layer_weights', return_value=weights):
                    result = score_deck(
                        l0_passed=True, l1_results=[CheckResult('no_overlap', True, 1.0)],
                        l3=L3Summary(overall_score_5=3.0, validated=validated),
                    )
                    self.assertAlmostEqual(result.weights_used.get('l3', 0), weight)
                    self.assertAlmostEqual(result.total_100, 100 - 50 * weight)

    def test_report_language_does_not_change_scores_or_identity(self):
        result = self.run_score()
        page = self.work / 'deck.report.html'
        card = self.work / 'deck.scorecard.md'
        self.assertIn('<html lang="en">', page.read_text())
        self.assertIn('Overall score: 77.50', card.read_text())
        self.assertEqual(self.run_score('--lang', 'zh'), result)
        self.assertIn('<html lang="zh">', page.read_text())
        self.assertIn('综合得分: 77.50', card.read_text())

    def test_original_evidence_and_page_numbers(self):
        from core.report import render_html, render_scorecard

        evidence = '原始证据 | <b>42</b>'
        data = {
            'score': {'total_100': 0, 'components': {'l1': 0, 'l2': 0.75}},
            'l1': {'checks': [{'checker': 'no_overflow', 'status': 'na', 'score': 0,
                               'message': '本页无需检测'}]},
            'l2': {'l2b': {'contradictions': [{'locator': {'slide': 0}, 'claim': evidence}]},
                   'l2d': {'claims': [{'slide': 1, 'text': evidence, 'verdict': 'contradict',
                                       'cited_urls': ['https://example.org/source']}]}},
            'l3': {'dimensions_5': {'composition_alignment': 4.5}},
        }
        before = json.dumps(data)
        page, card = render_html(data), render_scorecard(data)
        self.assertIn('原始证据 | &lt;b&gt;42&lt;/b&gt;', page)
        self.assertIn(r'原始证据 \| &lt;b&gt;42&lt;/b&gt;', card)
        self.assertIn('https://example.org/source', card)
        self.assertIn('| 1 | L2B', card)
        self.assertIn('| 1 | L2D', card)
        self.assertIn('Text overflow | Not applicable | —', card)
        self.assertIn('Composition alignment | 4.50', card)
        self.assertNotIn('本页无需检测', page)
        self.assertIn('Overall score: 0.00', card)
        self.assertIn('75.00', card)
        self.assertEqual(json.dumps(data), before)

    def test_kernel_language(self):
        from core.report import render_html, render_scorecard

        self.assertIn('PPT 评测报告', render_html({}, lang='zh'))
        self.assertRegex(render_scorecard({}, lang='zh'), '[一-龥]')
        with self.assertRaises(ValueError):
            render_html({}, lang='fr')

    def test_interactive_single_layer_in_both_languages(self):
        from PIL import Image
        from core.report import render_html

        image = self.task / 'slide.png'
        Image.new('RGB', (160, 90), 'white').save(image)
        data = {
            'layers': {'l1': {'score_100': 83.25, 'status': 'complete'}},
            'deck': {'slide_count': 2}, 'total_100': None,
            'l1': {'checks': [
                {'checker': 'editable_ratio', 'passed': True, 'status': 'ok', 'score': 1},
                {'checker': 'min_contrast', 'status': 'na'},
                {'checker': 'no_overlap', 'passed': False, 'status': 'ok', 'score': 0.8,
                 'evidence': {'offenders': [{'slide': 1, 'bbox': [1, 1, 2, 2]}]}},
            ]},
        }
        for lang in ('en', 'zh'):
            page = render_html(data, slide_images=[str(image)] * 2, lang=lang)
            self.assertIn('>83.25</span>', page)
            self.assertNotIn('Not available', page)
            self.assertNotIn('L2 ·', page)
            self.assertIn('class="l1-group fail" open', page)
            self.assertIn('class="l1-group pass">', page)
            self.assertIn('class="l1-group muted">', page)
            self.assertIn('href="#slide-2"', page)
            self.assertIn('id="slide-2"', page)
            self.assertEqual(page.count('class="ann-frame"'), 2)
            self.assertIn('data-scope="all"', page)
            self.assertIn('data-scope="page"', page)
            self.assertIn('class="zoom-overlay"', page)

    def test_cross_slide_links_without_images(self):
        from core.report import render_html

        data = {'deck': {'slide_count': 2}, 'l2': {'l2e': {'cross_findings': [
            {'code': 'conflict', 'slides': [1, 2], 'detail': 'Conflict across slides'}
        ]}}}
        for lang in ('en', 'zh'):
            page = render_html(data, lang=lang)
            self.assertIn('id="cross-text-1"', page)
            self.assertIn('href="#cross-text-1"', page)
            self.assertIn('id="slide-2"', page)
            self.assertNotIn('class="ann-frame"', page)

    def test_full_report_layout_and_evidence_navigation(self):
        from lxml import html
        from core.report import render_html

        data = {
            'deck': {'slide_count': 2},
            'merge_provenance': {'cohort': 'Example', 'title': 'Data & charts'},
            'score': {'total_100': 80, 'components': {'l1': 0.9, 'l2': 0.8, 'l3': 0.7},
                      'weights_used': {'l1': 0.35, 'l2': 0.30, 'l3': 0.35}},
            'l1': {'checks': [{'checker': 'no_overlap', 'status': 'ok', 'score': 0.8,
                               'passed': False, 'evidence': {'offenders': [{'slide': 1}]}}]},
            'l2': {'l2d': {'claims': [{'slide': 1, 'verdict': 'contradict', 'text': '<b>claim</b>'}]}},
            'l3': {'per_item': [{'slide': 0, 'dimension': 'composition_alignment',
                                 'evidence': [{'polarity': 'negative', 'observation': 'Spacing'}]}]},
        }
        before = json.dumps(data)
        for lang in ('zh', 'en'):
            doc = html.fromstring(render_html(data, lang=lang))
            cards = doc.xpath('//details[@class="card layer-card"]')
            self.assertEqual([c.get('id') for c in cards], ['l1', 'l2', 'l3', None, 'preview', None, None])
            self.assertEqual([c.get('id') for c in cards if 'open' in c.attrib], ['preview'])
            self.assertEqual(doc.xpath('//h1/text()'), ['Example · Data & charts'])
            self.assertEqual(doc.xpath('//*[@class="top-score"]/text()'), ['80.00'])
            self.assertEqual(len(doc.xpath('//*[@class="layer-weight"]')), 3)
            self.assertEqual(doc.xpath('//li[@class="evidence-jump-item"]//a/@href'),
                             ['#slide-2', '#slide-1', '#slide-1'])
            self.assertFalse(doc.xpath('//li[@class="evidence-jump-item"]//b'))
            self.assertTrue(doc.xpath('//*[@data-evidence-return]'))
            for href in doc.xpath('//a[@data-evidence-page]/@href'):
                self.assertIsNotNone(doc.get_element_by_id(href[1:]))
        self.assertEqual(json.dumps(data), before)

    def test_reviewed_l3_locator_is_display_only(self):
        from PIL import Image
        from lxml import html
        from core.report import render_html

        image = self.task / 'render.png'
        Image.new('RGB', (160, 90), 'white').save(image)
        audit = {
            'action': 'suppressed',
            'original_evidence': {'polarity': 'negative', 'observation': 'Overlapping text',
                                  'bbox': [100, 100, 300, 300]},
            'l1_flags': [{'object_ids': ['a', 'b'], 'charge_refs': [{'check': 'no_overlap'}]}],
        }
        data = {
            'deck': {'slide_width_in': 10, 'slide_height_in': 10},
            'l1': {'checks': [{'checker': 'no_overlap', 'status': 'ok', 'passed': False,
                               'evidence': {'offenders': [{'slide': 0, 'shapes': ['a', 'b'],
                                                           'bbox': [1, 1, 2, 2]}]}}]},
            'l3': {'per_item': [{'dimension': 'composition_alignment', 'slide': 0,
                                 'l1_dedup_audit': [audit, audit]}]},
        }
        self.assertNotIn('class="ann-box-l3"', render_html(data, slide_images=[str(image)]))
        data['l1']['checks'][0]['evidence']['offenders'][0]['shapes'] = ['c', 'd']
        data['reviewed_corrections'] = [{'page': 1, 'removed_finding': {'shapes': ['a', 'b']},
                                         'measurement': {'min_solid_ink_pixel_distance': 12}}]
        before = json.dumps(data)
        for lang in ('en', 'zh'):
            doc = html.fromstring(render_html(data, lang=lang, slide_images=[str(image)]))
            self.assertEqual(len(doc.xpath('//*[@class="ann-box-l3"]')), 1)
            self.assertIn('12 px', doc.xpath('string(//*[@class="overlap-review"])'))
            self.assertTrue(doc.xpath('//*[@data-layer="l3"]'))
        self.assertEqual(json.dumps(data), before)

    def test_english_dimension_scores_keep_the_score_colors(self):
        from core.report import render_html

        page = render_html({
            'l3': {'per_item': [{'slide': 0, 'dimension': 'typography_readability', 'score': 2.0}],
                   'slide_results': [{'slide_index': 0, 'slide_score': 2.0}]},
        }, lang='en')
        self.assertIn('l3-dim-score" style="color:#e74c3c"', page)
        self.assertIn('l3-page-score" style="color:#e74c3c"', page)

    def test_pending_layer_prevents_total(self):
        result = self.run_score(pending=True)
        self.assertEqual(result['layers']['l2']['status'], 'pending')
        self.assertIsNone(result['total_100'])

    def test_directory_change_requires_new_work(self):
        refs = self.task / 'refs'
        refs.mkdir()
        source = refs / 'numbers.txt'
        source.write_text('42')
        options = ('--attachments', str(refs), '--layers', 'l1', '--profile', 'calibrated')
        result = self.run_score(*options)
        self.assertEqual(result['preset'], 'calibrated-v1.1')
        self.assertIsNone(result['total_100'])
        self.assertEqual((self.work / 'case/turns/001/attachments/numbers.txt').read_text(), '42')
        source.write_text('43')
        with self.assertRaisesRegex(ValueError, 'new --work'):
            self.run_score(*options)

    def test_task_archive(self):
        archive = self.task / 'environment/workspace.tar.gz'
        archive.parent.mkdir()
        with tarfile.open(archive, 'w:gz') as tar:
            tar.add(self.task / 'instruction.md', arcname='refs/brief.md')
        self.run_score('--layers', 'l1')
        brief = self.work / 'case/turns/001/attachments/refs/brief.md'
        self.assertEqual(brief.read_bytes(), (self.task / 'instruction.md').read_bytes())

    def test_structural_tail_rounds_down(self):
        from core.scoring.score import structural_tail_score

        rows = [{'slide': i, 'page_score': x} for i, x in enumerate([0.4, 1, 1, 1, 1, 1], 1)]
        result = structural_tail_score({'slides': rows}, [], alpha=0.5, tail_fraction=0.2)
        self.assertEqual(result['tail_count'], 1)
        self.assertAlmostEqual(result['score'], 0.65)

    def test_paper_resources(self):
        from core.framework import _weights
        from l3.quality.rubric import DEFAULT_RUBRIC, load_rubric
        from release_config import PAPER

        self.assertTrue(_weights(), 'Missing framework weights would silently use defaults')
        rubric = ROOT / PAPER['l3']['rubric']
        self.assertEqual(Path(DEFAULT_RUBRIC), rubric)
        self.assertEqual(load_rubric(str(rubric)).fingerprint(), PAPER['l3']['rubric_fingerprint'])
        self.assertTrue((ROOT / 'l2/fidelity/l2_rubric_v1.3.yaml').is_file())

    def test_shared_whitespace_checker(self):
        from core.whitespace.measurement import whitespace_service
        from l1.constraints import CHECKERS

        self.assertIs(CHECKERS['whitespace_service'], whitespace_service)

    def test_l1_entry_point(self):
        case = self.task / 'example'
        subprocess.run([sys.executable, str(ROOT / 'examples/synthetic_case.py'), str(case)], check=True)
        result = subprocess.check_output(
            [sys.executable, str(ROOT / 'l1/evaluate.py'), str(case)],
            cwd=self.task, env=dict(os.environ, PPT_EVAL_WORK_ROOT=str(self.work)),
        )
        metrics = json.loads(result)['metrics']
        self.assertEqual(list(metrics), ['l1_constraints'])
        self.assertEqual(metrics['l1_constraints']['status'], 'complete')
        turn = case / 'turns/001'
        subprocess.run([
            sys.executable, str(ROOT / 'deskeval'), 'score', str(turn / 'deliverables/example.pptx'),
            '--request', str(turn / 'request.txt'), '--work', str(self.task / 'report'), '--layers', 'l1',
        ], cwd=self.task, check=True, stdout=subprocess.DEVNULL)
        card = (self.task / 'report/deck.scorecard.md').read_text()
        self.assertIn('Elements outside the slide', card)
        self.assertNotRegex(card, '[一-龥]')
        self.assertIn('Overall score: Not available', card)
        details = json.loads((self.task / 'report/l1.details.json').read_text())
        page = (self.task / 'report/deck.report.html').read_text()
        self.assertNotIn('Not available', page)
        self.assertNotIn('Content reliability', page)
        self.assertIn('class="top-score"', page)
        if details['environment']['render_status'] == 'ok':
            self.assertIn('data:image/png;base64,', page)

    def test_report_embeds_assets(self):
        from core.report.html import CSS, SCRIPT, render_html

        page = render_html({})
        self.assertTrue(CSS.strip() and SCRIPT.strip())
        self.assertIn(f'<style>{CSS}</style>', page)
        self.assertIn(f'<script>{SCRIPT}</script>', page)
        self.assertNotIn('<script src=', page)

    def test_l2_install_order(self):
        # Import in a fresh process: activation modifies shared engine modules.
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([
            '.', 'l2/adapter',
        ]))
        output = subprocess.check_output([
            sys.executable, '-B', '-c',
            "import sys, agent_l2; print(' '.join(k for k in sys.modules if k.startswith('rc1_live_')))",
        ], cwd=ROOT, env=env, text=True)
        self.assertEqual(output.split(), [
            'rc1_live_l2_runtime', 'rc1_live_specificity', 'rc1_live_allowances',
            'rc1_live_repetition', 'rc1_live_quotes', 'rc1_live_boundary',
            'rc1_live_agenda', 'rc1_live_claim_roles', 'rc1_live_numeric_pool',
            'rc1_live_numeric_review', 'rc1_live_numeric',
        ])
