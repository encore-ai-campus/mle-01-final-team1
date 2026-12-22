"""Fixed-model data expansion experiment. All writes belong to the v2 run."""
from engine import local_model
from engine.official_eval import load_official
from engine.primary_data import (coverage, evaluate_records, hash_value,
                                 read_json, write_json)
from engine.workflow import Workflow, _freeze
from .prepare import prepare_rows

STAGES = ['07_v2_training', '08_v2_test', '09_v2_upload']
RUN = 'full_selection_v2_01'
METRICS = ('exact_match', 'multi_template_exact', 'strategy_positive_exact',
           'template_macro_f1_supported', 'valid_rate')


class SelectionV2(Workflow):
    def __init__(self, root):
        super().__init__(root, freeze=False)
        self.original = self.splits['test']
        self.source = self.out
        self.out = self.root / 'runs' / RUN
        if self.out.is_symlink() or self.out.resolve() == self.source.resolve():
            raise ValueError('Use separate v1 and v2 runs')
        _, _, core, extra, _, _, added, self.provenance, self.audit = prepare_rows(self.root)
        self.splits = {s: core[s] + added[s] + extra[s] for s in added}
        self.dev = self.splits['dev']
        self.challenge = added['test']
        self.coverage = {s: coverage(rows, self.cat) for s, rows in self.splits.items()}
        self.cfg = dict(self.cfg, run_name=RUN, smoke=False, dev_limit=None,
                        final_epochs=3, learning_rate=1e-4, pilot_max_steps=-1)
        self.experiment = dict(self.experiment, config=self.cfg, source=self.source.name,
                               dev_ids=[r['id'] for r in self.dev], pilot_ids=[],
                               selection_v2={s: hash_value(rows) for s, rows in self.splits.items()})
        self.check_compatible()

    def baseline(self):
        old = Workflow(self.root, freeze=False)
        if old.out != self.source or old.cfg['smoke']:
            raise ValueError('Select the completed v1 full run in configs/run.json')
        choice = old._final_ready()
        if (choice['model_key'], choice['method_key']) != ('qwen8', 'lora32'):
            raise ValueError('Expected v1 Qwen3-8B BF16 LoRA32')
        return dict(choice, basis='Fixed v1 base revision and method for selection v2'), old._verified_adapter_hash

    def start(self):
        # Called inside final_train's existing execution lock. No API baseline is needed.
        self.check_compatible()
        final = self.out / 'final'
        if any((final / 'checkpoints').glob('checkpoint-*')) and not (final / 'training_config.json').is_file():
            raise ValueError('Cannot resume checkpoints without their training configuration')
        choice, digest = self.baseline()
        _freeze(self.out / 'experiment.json', self.experiment)
        _freeze(self.out / 'reference.json', {'adapter_hash': digest})
        _freeze(self.out / 'final_choice.json', choice)
        write_json(self.out / 'selection_v2_audit.json', self.audit)
        write_json(self.out / 'selection_v2_provenance.json', self.provenance)
        return self

    def _final_ready(self):
        self.check_compatible()
        choice = super()._final_ready()
        if (choice['model_key'], choice['method_key']) != ('qwen8', 'lora32'):
            raise ValueError('Unexpected v2 selection')
        return choice

    def groups(self, split):
        if split == 'official':
            return {'official': load_official(self.data, self.cat)[0]}
        if split == 'test':
            return {'original': self.original, 'challenge': self.challenge}
        raise ValueError('Expected test or official')

    def compare(self):
        with self.execution():
            choice = self._final_ready()
            original_choice, digest = self.baseline()
            if choice != original_choice or digest != read_json(self.out / 'reference.json')['adapter_hash']:
                raise ValueError('Reference adapter changed since 07')
            for split in ('test', 'official'):
                rows = sum(self.groups(split).values(), [])
                for label, folder in [('v1', self.source), ('v2', self.out)]:
                    local_model.evaluate_local(
                        self.model_map['qwen8'], choice['model_revision'], 'bf16',
                        folder / 'final/adapter', rows, self.cat, self.prompt, self.cfg,
                        self.out / 'comparison', f'{label}_{split}', include_catalog=False)
            table = self.final_table('test') + self.final_table('official')
            write_json(self.out / 'comparison/summary.json', table)
            return table

    def final_table(self, split='test'):
        """Validate both arms before displaying results or allowing stage 09."""
        choice = self._final_ready()
        groups = self.groups(split)
        rows = sum(groups.values(), [])
        hashes = {'v1': read_json(self.out / 'reference.json')['adapter_hash'],
                  'v2': self._verified_adapter_hash}
        results = {}
        for label, digest in hashes.items():
            result = read_json(self.out / f'comparison/{label}_{split}_result.json')
            self._check_result(result, rows)
            expected = dict(adapter_hash=digest, model=self.model_map['qwen8'],
                            revision=choice['model_revision'], quantization='bf16',
                            max_length=self.cfg['max_length'], max_new_tokens=self.cfg['max_new_tokens'],
                            decoding='greedy')
            if any(result['signature'].get(k) != v for k, v in expected.items()):
                raise ValueError(f'{label} evaluation does not match stage 07')
            results[label] = {r['id']: r for r in result['records']}
        table = []
        for group, subset in groups.items():
            scores = {label: evaluate_records([by_id[r['id']] for r in subset], self.cat)
                      for label, by_id in results.items()}
            for key in METRICS:
                a, b = (scores[label].get(key) for label in ('v1', 'v2'))
                table.append(dict(group=group, n=len(subset), metric=key, v1=a, v2=b,
                                  delta_pp=None if None in (a, b) else round((b-a)*100, 3)))
        return table


def report(w, stage):
    folder = w.out / 'reports'
    folder.mkdir(parents=True, exist_ok=True)
    lines = [f'# Selection v2 · {stage}', '', RUN, '']
    for split, counts in w.audit['splits'].items():
        lines.append(f"- {split} {counts['original']['n']} + {counts['added']['n']} = {counts['combined']['n']}")
    dev = w.out / 'final/dev_result.json'
    if dev.exists():
        lines.append(f"\nDev exact match {read_json(dev)['metrics']['exact_match']:.2%}")
    summary = w.out / 'comparison/summary.json'
    if summary.exists():
        lines.extend(['', '| Set | n | Metric | v1 | v2 | Δ pp |', '|---|---:|---|---:|---:|---:|'])
        for row in read_json(summary):
            lines.append('| {group} | {n} | {metric} | {v1} | {v2} | {delta_pp} |'.format(**row))
    receipt = w.out / 'upload.json'
    if receipt.exists():
        lines.append(read_json(receipt)['commit'])
    path = folder / (stage + '.md')
    path.write_text('\n'.join(lines)+'\n', encoding='utf-8')
    print(path)
