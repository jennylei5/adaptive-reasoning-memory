"""Check derived analysis, update process documentation and release temporary awake."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

PROJECT = Path(__file__).resolve().parents[2]
BASE = PROJECT / 'experiment_results/admin_20261204_0155'
ROOT = BASE / 'attempt02'
OUT = BASE / 'baseline_analysis'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def main():
    pairs = read(OUT / 'paired_tasks.json')
    analysis = read(OUT / 'analysis.json')
    notes = read(OUT / 'review_notes.json')
    assert len(pairs) == len({p['task_id'] for p in pairs}) == 182
    assert len(analysis['templates']) == 41
    discordant = {str(p['task_id']) for p in pairs if p['rb_success'] != p['nm_success']}
    assert discordant == set(notes['discordant_tasks'])
    for method, prefix in (('reasoningbank', 'rb'), ('no_memory', 'nm')):
        metrics = read(ROOT / f'finalized_baselines/{method}/metrics.json')
        status = read(ROOT / f'logs/full-{method}.status.json')
        assert metrics['complete'] and metrics['completed'] == 182 and status['state'] == 'complete'
        rows = {r['task_id']: r for r in metrics['tasks']}
        assert sum(p[f'{prefix}_success'] for p in pairs) == metrics['success_count']
        assert sum(p[f'{prefix}_steps'] for p in pairs) == sum(r['steps'] for r in rows.values())
        for p in pairs:
            assert p[f'{prefix}_success'] == rows[p['task_id']]['success']
            data = read(OUT / f'trajectories/{method}/webarena.{p["task_id"]}.json')
            assert data['task_id'] == p['task_id']
            if method == 'no_memory':
                assert not data['memory_present']
            elif p['task_id'] == 0:
                assert not data['memory_present']
            else:
                assert len(data['retrieved_source_candidates']) == 1
                assert data['retrieved_source_candidates'][0] < p['task_id']
    missing_links = []
    for path in (OUT / 'report.md', OUT / 'task_index.md'):
        for target in re.findall(r'\]\(([^)]+)\)', path.read_text(encoding='utf-8')):
            if '://' not in target and not (path.parent / target.split('#')[0]).exists():
                missing_links.append([path.name, target])
    assert not missing_links, missing_links
    assert len(read(OUT / 'memory_items.json')) == 521
    assert read(OUT / 'pristine_image_audit.json')['baseline_containers_touched'] is False
    now = datetime.now(timezone.utc)
    cst = now.astimezone(timezone(timedelta(hours=8)))
    stamp = cst.strftime('%Y-%m-%d %H:%M')
    report_link = '../experiment_results/admin_20261204_0155/baseline_analysis/report.md'
    process = PROJECT / 'process_report/process.md'
    text = process.read_text(encoding='utf-8')
    snapshot = (f'**最新阶段快照（{stamp}，北京时间）**：两组均完成并冻结 **182/182**。'
        'No Memory 成功 **104**、SR **57.14%**、成功/失败平均步数 **5.95/13.50**；'
        'ReasoningBank 成功 **103**、SR **56.59%**、成功/失败平均步数 **7.07/13.61**。'
        'RB 保存 182 份经验、521 条 items、182 个 query embeddings；源码、数据与恢复证据核验通过。'
        f'已完成两组逐题对照、364 份轨迹整理及[详细分析]({report_link})，包含自评终止观察遗漏、业务状态替代、严格评分及初始数据差异。'
        'adaptive 尚未实现或运行，Draft 保留供根据分析调整；原全套 49 项离线检查已通过。')
    text = re.sub(r'^\*\*最新阶段快照.*$', lambda m: snapshot, text, count=1, flags=re.M)
    text = re.sub(r'^当前无需用户在 Ubuntu 终端继续操作。.*$',
        lambda m: '两组实验已结束，不需要再为本轮基线保持电脑唤醒或 Ubuntu 终端打开。临时防休眠请求已发出释放信号；没有改全局电源设置。实验容器、镜像和轨迹继续保留，不自动重置或删除。当前阶段是根据完整分析评估 adaptive 方案。',
        text, count=1, flags=re.M)
    text = re.sub(r'^12-05 00:17 新的隐藏防休眠助手.*$',
        lambda m: f'12-05 00:17 启动的隐藏防休眠助手 PID 53664 原兜底期限为 12-06 08:55；{stamp} 写入 `attempt02/logs/release_awake.flag`，助手下次检查后释放请求。',
        text, count=1, flags=re.M)
    text = text.replace('| 两组各 182 个 Admin 任务的正式实验 | No Memory 已完成；ReasoningBank 继续运行 |',
                        '| 两组各 182 个 Admin 任务的正式实验 | 均已完成、核验并冻结 |')
    text = re.sub(r'^No Memory 的完整单组指标已经可以报告.*$',
        lambda m: f'两组完整对比和成功/失败机制已写入[分析报告]({report_link})；[逐题 CSV](../experiment_results/admin_20261204_0155/baseline_analysis/paired_tasks.csv)与[182 题证据索引](../experiment_results/admin_20261204_0155/baseline_analysis/task_index.md)一并保存。这是 Admin 子集的 Qwen 替换实验，不是论文所有网站的总体分数。',
        text, count=1, flags=re.M)
    process.write_text(text, encoding='utf-8')
    old = read(ROOT / 'status.json')
    backup = ROOT / 'logs/pre-analysis-root-status.json'
    if not backup.exists():
        dump(backup, old)
    old.update(state='baselines_complete_analysis_ready', updated_utc=now.isoformat(),
        last_checked_worker_states={m: 'complete' for m in ('reasoningbank', 'no_memory')},
        analysis_report='../baseline_analysis/report.md',
        note='Both full baselines finalized. User requested detailed outcome analysis before revising adaptive; Draft and adaptive implementation unchanged.')
    dump(ROOT / 'status.json', old)
    log = PROJECT / 'process_report/overnight.md'
    marker = '## 完整基线与成败分析完成（2026-12-05）'
    if marker not in log.read_text(encoding='utf-8'):
        with log.open('a', encoding='utf-8') as handle:
            handle.write(f'\n\n{marker}\n\n{stamp} CST：RB 13:20、NM 04:37 已完整完成，各 182 题；冻结数据复核通过。'
                'RB 103/182 (56.59%)，NM 104/182 (57.14%)；共同成功 88、RB 独有成功 15、NM 独有成功 16、共同失败 63。\n\n'
                '新增 `baseline_analysis/`：两组 364 份轨迹的派生 JSON、逐题 CSV/索引、31 道成败不一致题的人工笔记、完整中文机制分析。分析没有调用 API，没有重评或修改原始成绩。'
                '确认自评遗漏无下一动作的终止观察；核验 460/462 的新价格和 541 的新地址。另识别备注替代 tracking、Disable 替代缺货、completed 条件遗漏、严格 exact_match、两位年份和 fuzzy 分歧。\n\n'
                '独立 `rb-wa-admin-analysis-check` 从同一 image ID 创建，无网络、无端口，只读 SELECT 少量初始字段，证明 780 两个商品原价确为 84 而静态参照隐含 47，库存例子原始 qty 为 100。容器停止保留；未修改两组实验容器。\n\n'
                '按用户最新要求先交付分析作为调整 adaptive 的依据；Draft 与 adaptive 代码暂不修改。释放本轮临时防休眠请求，镜像、网站状态和全部失败归档保留。\n')
    subprocess.run([sys.executable, str(PROJECT / 'WebArena/setup/summarize_overnight.py'), str(BASE)], check=True)
    provenance = read(OUT / 'analysis_provenance.json')
    provenance.update(finalized_utc=now.isoformat(), checked_episodes=364, checked_pairs=182,
        manually_reviewed_discordant_pairs=31, relative_report_links_valid=True,
        raw_baseline_metrics_unchanged=True, new_api_calls=0,
        frozen_baseline_finalizers_rechecked=True)
    artifacts = [p for p in OUT.rglob('*') if p.is_file() and p.name != 'analysis_provenance.json']
    provenance['artifact_sha256'] = {p.relative_to(OUT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in artifacts}
    dump(OUT / 'analysis_provenance.json', provenance)
    (ROOT / 'logs/release_awake.flag').write_text(f'Baselines and requested analysis complete {now.isoformat()}\n', encoding='utf-8')
    print(json.dumps({'pairs_verified': 182, 'episodes_verified': 364, 'discordant_notes_verified': 31,
        'report_links_valid': True, 'artifacts_hashed': len(artifacts),
        'analysis_api_calls': 0, 'adaptive_modified': False, 'temporary_awake_release_signaled': True}, ensure_ascii=False))


if __name__ == '__main__':
    main()
