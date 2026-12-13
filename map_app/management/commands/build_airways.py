"""Собирает GeoJSON воздушных трасс и МВЛ из приказа Минтранса России
от 23.07.2020 N 249 «Об утверждении маршрутов обслуживания воздушного движения».

Источник — текст приказа в HTML (по умолчанию копия на rulaws.ru).
В приказе пять таблиц: 1.1 трассы, 1.2 маршруты зональной навигации,
1.3 МВЛ (все три — открытые для международных полётов), 2.1 трассы
и 2.2 МВЛ (не открытые для международных полётов). Маршруты в таблицах
не названы, только пронумерованы, поэтому в properties лежит номер.

    python manage.py build_airways
    python manage.py build_airways --source сохранённый.html
"""
import html
import json
import re
from pathlib import Path

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

SOURCE_URL = 'https://rulaws.ru/acts/Prikaz-Mintransa-Rossii-ot-23.07.2020-N-249/'
OUTPUT = Path(settings.BASE_DIR) / 'map_app' / 'static' / 'map_app' / 'airways' / 'mintrans_249.geojson'

# Порядок таблиц в приказе
SECTIONS = [
    ('1.1', 'awy', True),    # воздушные трассы, международные
    ('1.2', 'rnav', True),   # маршруты зональной навигации, международные
    ('1.3', 'mvl', True),    # МВЛ, международные
    ('2.1', 'awy', False),   # воздушные трассы, внутренние
    ('2.2', 'mvl', False),   # МВЛ, внутренние
]

ROW_RE = re.compile(r'<tr[^>]*>(.*?)</tr>', re.S)
CELL_RE = re.compile(r'<td[^>]*>(.*?)</td>', re.S)
TAG_RE = re.compile(r'<[^>]+>')
# 534102с — ГГММСС + с/ю; 1044601в — ГГГММСС + в/з (буквы бывают и латиницей)
LAT_RE = re.compile(r'^(\d{2})(\d{2})(\d{2}(?:[.,]\d+)?)\s*([сСcCюЮ])')
LON_RE = re.compile(r'^(\d{3})(\d{2})(\d{2}(?:[.,]\d+)?)\s*([вВзЗ])')


def _dms(deg, minutes, seconds):
    return int(deg) + int(minutes) / 60 + float(seconds.replace(',', '.')) / 3600


def parse_lat(text):
    m = LAT_RE.match(text)
    if not m:
        return None
    value = _dms(*m.group(1, 2, 3))
    return -value if m.group(4) in 'юЮ' else value


def parse_lon(text):
    m = LON_RE.match(text)
    if not m:
        return None
    value = _dms(*m.group(1, 2, 3))
    return -value if m.group(4) in 'зЗ' else value


def cell_texts(row_html):
    return [html.unescape(TAG_RE.sub('', c)).strip() for c in CELL_RE.findall(row_html)]


def parse_table(table_html):
    """Возвращает маршруты таблицы: [{'num', 'points', 'levels', 'extra'}]."""
    routes = []
    current = None
    for row_html in ROW_RE.findall(table_html):
        cells = cell_texts(row_html)
        lat_idx = next((i for i, c in enumerate(cells) if parse_lat(c) is not None), None)
        # Номер маршрута стоит в первой ячейке первой строки маршрута (rowspan)
        if lat_idx == 1 and cells[0].isdigit():
            current = {'num': int(cells[0]), 'points': [], 'levels': [], 'extra': ''}
            routes.append(current)
            cells = cells[1:]
            lat_idx = 0
        if current is None:
            continue  # шапка таблицы
        rest = cells
        if lat_idx is not None and lat_idx + 1 < len(cells):
            lon = parse_lon(cells[lat_idx + 1])
            if lon is not None:
                current['points'].append([lon, parse_lat(cells[lat_idx])])
                rest = cells[lat_idx + 2:]
        rest = [c for c in rest if c]
        if rest:
            if rest[0] not in current['levels']:
                current['levels'].append(rest[0])
            if len(rest) > 1 and not current['extra']:
                current['extra'] = rest[1]  # ширина трассы или навигационная спецификация
    return routes


def east_lon(points):
    """Западные долготы (Чукотка, граница с Анкориджем на 168°58'W) переводим
    в 180..360°, чтобы линии через 180-й меридиан не уходили через всю карту."""
    return [[lon + 360 if lon < -90 else lon, lat] for lon, lat in points]


class Command(BaseCommand):
    help = 'Собирает GeoJSON трасс и МВЛ из приказа Минтранса N 249'

    def add_arguments(self, parser):
        parser.add_argument('--source', help='Путь к сохранённому HTML приказа (по умолчанию скачивается)')
        parser.add_argument('--output', default=str(OUTPUT))

    def handle(self, *args, **opts):
        if opts['source']:
            text = Path(opts['source']).read_text(encoding='utf-8')
        else:
            resp = requests.get(SOURCE_URL, timeout=60)
            resp.raise_for_status()
            resp.encoding = 'utf-8'
            text = resp.text

        tables = re.findall(r'<table class="docTable">(.*?)</table>', text, re.S)
        if len(tables) != len(SECTIONS):
            raise CommandError(f'Ожидалось {len(SECTIONS)} таблиц, найдено {len(tables)}: формат источника изменился')

        features = []
        for (section, kind, international), table in zip(SECTIONS, tables):
            routes = parse_table(table)
            skipped = 0
            for r in routes:
                if len(r['points']) < 2:
                    skipped += 1
                    continue
                props = {
                    'section': section,
                    'kind': kind,
                    'international': international,
                    'num': r['num'],
                    'levels': '; '.join(r['levels']),
                }
                props['spec' if kind == 'rnav' else 'width_km'] = r['extra']
                features.append({
                    'type': 'Feature',
                    'properties': props,
                    'geometry': {
                        'type': 'LineString',
                        'coordinates': [[round(x, 5), round(y, 5)] for x, y in east_lon(r['points'])],
                    },
                })
            self.stdout.write(f'{section} {kind}: маршрутов {len(routes)}, без геометрии {skipped}')

        out = Path(opts['output'])
        out.parent.mkdir(parents=True, exist_ok=True)
        data = {
            'type': 'FeatureCollection',
            'source': 'Приказ Минтранса России от 23.07.2020 N 249',
            'features': features,
        }
        out.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
        self.stdout.write(self.style.SUCCESS(f'{len(features)} линий -> {out} ({out.stat().st_size // 1024} КБ)'))
