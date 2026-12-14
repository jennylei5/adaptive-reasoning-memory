"""Inspect a few original image DB values in a separate project-only container.

No ports/network, no browser or model, SELECT-only queries. Never touches the
baseline containers. Retains the separate container stopped as audit evidence.
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import time

PROJECT = Path(__file__).resolve().parents[2]
OUT = PROJECT / 'experiment_results/admin_20261204_0155/baseline_analysis'
NAME = 'rb-wa-admin-analysis-check'
LABEL = 'reasoningbank-original-admin'
IMAGE = 'sha256:993d1ee9c1355ad56b7e5282cb0308efbe09d74a517213d3f072f28b9409a591'


def docker(*args, check=True):
    result = subprocess.run(['docker', *args], capture_output=True, text=True, encoding='utf-8')
    if check and result.returncode:
        raise RuntimeError('Project Docker audit failed: ' + result.stderr[:300])
    return result


def main():
    existing = docker('container', 'inspect', NAME, check=False)
    if existing.returncode == 0:
        record = json.loads(existing.stdout)[0]
        if record['Image'] != IMAGE or record['Config']['Labels'].get('reasoningbank.project') != LABEL:
            raise RuntimeError('Unrecognized audit container')
        saved = OUT / 'pristine_image_audit.json'
        if saved.exists():
            print(saved.read_text(encoding='utf-8'))
            return
        if not record['State']['Running']:
            docker('start', NAME)
    else:
        docker('run', '-d', '--name', NAME, '--network', 'none', '--label', f'reasoningbank.project={LABEL}', IMAGE)
    print('Separate original-image audit container started; waiting for its local DB.', flush=True)
    try:
        ready = False
        for _ in range(60):
            if docker('exec', NAME, 'mysqladmin', 'ping', '-u', 'magentouser', '-pMyPassword', '--silent', check=False).returncode == 0:
                ready = True
                break
            time.sleep(2)
        if not ready:
            raise RuntimeError('Audit container DB not ready')
        queries = {
            'prices': "SELECT d.entity_id,p.sku,d.store_id,d.value FROM catalog_product_entity_decimal d JOIN catalog_product_entity p ON d.entity_id=p.entity_id JOIN eav_attribute a ON d.attribute_id=a.attribute_id WHERE a.attribute_code='price' AND a.entity_type_id=4 AND d.entity_id IN (1264,1267) ORDER BY d.entity_id,d.store_id;",
            'stock': "SELECT product_id,qty,is_in_stock FROM cataloginventory_stock_item WHERE product_id IN (544,547,550,553,1836,1838) ORDER BY product_id;",
            'locale': "SELECT path,value FROM core_config_data WHERE path IN ('general/locale/code','general/locale/timezone');"}
        result = {'generated_utc': datetime.now(timezone.utc).isoformat(), 'container_name': NAME,
            'image_id': IMAGE, 'network': 'none', 'baseline_containers_touched': False,
            'queries_read_only': True, 'queries': {}, 'note': 'Unmodified DB from the exact same image used by both baselines; no site configuration changes or agent actions.'}
        for key, sql in queries.items():
            answer = docker('exec', NAME, 'mysql', '-u', 'magentouser', '-pMyPassword', 'magentodb', '--batch', '-e', sql)
            result['queries'][key] = {'sql': sql, 'tsv': answer.stdout}
        info = json.loads(docker('container', 'inspect', NAME).stdout)[0]
        result['container_id'] = info['Id']
        (OUT / 'pristine_image_audit.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    finally:
        docker('stop', NAME)
        print('Separate audit container stopped and retained.', flush=True)


if __name__ == '__main__':
    main()
