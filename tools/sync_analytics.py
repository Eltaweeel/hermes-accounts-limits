"""Maintain one analytics implementation while shipping two self-contained packages."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOUNDARY = 'def analytics_config_path('


def main():
    catalog = ROOT / 'catalog/dashboard/usage_analytics.py'
    standalone = ROOT / 'dashboard/usage_analytics.py'
    source = standalone.read_text(encoding='utf-8')
    target = catalog.read_text(encoding='utf-8')
    result = target[:target.index(BOUNDARY)] + source[source.index(BOUNDARY):]
    if result != target:
        catalog.write_text(result, encoding='utf-8')


if __name__ == '__main__':
    main()
