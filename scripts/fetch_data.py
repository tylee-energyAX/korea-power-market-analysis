# -*- coding: utf-8 -*-
"""
Download the two public datasets used by the dashboard and write tidy hourly CSVs.
대시보드가 쓰는 공개 데이터 2종을 내려받아 시간별 CSV로 정리한다.

1) 육지 시간별 SMP  — 한국전력거래소 전력통계정보시스템(EPSIS)
   https://epsis.kpx.or.kr/epsisnew/selectEkmaSmpShdChart.do?menuId=040202
   (공공데이터포털 '한국전력거래소_육지 일별 시간별 SMP 정보' 15150708 의 원 제공처)
2) 시간별 전국 전력수요량 — 공공데이터포털, 한국전력거래소 제공 (15065266)
   https://www.data.go.kr/data/15065266/fileData.do  (연도별 파일: 2023, 2024 과거 데이터 + 2025 최신본)

Output (KST, hour-ending: 'YYYY-MM-DD HH:00' 은 그 시각에 끝나는 1시간, 24시 = 익일 00:00)
  data/smp_land_hourly.csv          Datetime, SMP_실적        [원/kWh]
  data/demand_national_hourly.csv   Datetime, 전국_수요_실적   [MWh, 발전단 기준]

Values are copied as published: no interpolation, no unit conversion.
값은 공표값 그대로 옮긴다(보간·단위환산 없음). 누락 시간이 있으면 멈추고 알린다.

Usage:  python scripts/fetch_data.py
"""
import io, json, os, re, sys, time, zipfile, http.cookiejar, urllib.parse, urllib.request
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'data')
START, END = '2023-01-01', '2025-12-31'          # 대시보드 기간(수요 공개본이 있는 완전 연도)

UA = [('User-Agent', 'Mozilla/5.0 (public-data-fetch)')]


def opener():
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    op.addheaders = UA
    return op


def hour_ending(date_col, hour_col):
    """날짜 + 'N시'(1~24) → 구간 끝 시각. 24시는 익일 00:00."""
    return pd.to_datetime(date_col) + pd.to_timedelta(hour_col, unit='h')


# ---------------------------------------------------------------- SMP (EPSIS)
def fetch_smp():
    op = opener()
    op.open('https://epsis.kpx.or.kr/epsisnew/selectEkmaSmpShdChart.do?menuId=040202').read()  # 세션 쿠키
    rows = []
    for m0 in pd.date_range(START, END, freq='MS'):
        m1 = m0 + pd.offsets.MonthEnd(0)
        body = urllib.parse.urlencode({'beginDate': m0.strftime('%Y%m%d'), 'endDate': m1.strftime('%Y%m%d'),
                                       'selYear': m0.year, 'selMonth': f'{m0.month:02d}',
                                       'selKind': 'land', 'locale': ''}).encode()
        txt = op.open('https://epsis.kpx.or.kr/epsisnew/selectEkmaSmpShd.ajax', body).read().decode('utf-8')
        # 응답: 하루마다 c1..c24(01~24시) [+ c25~27 요약값] 다음에 gridData.push({"Date":"YYYY/MM/DD", ...})
        for block, day in re.findall(r'((?:c\d+\s*=\s*textFormmat\("[^"]*",count\);\s*)+)gridData\.push\(\{"Date":"([^"]+)"', txt):
            vals = dict(re.findall(r'c(\d+)\s*=\s*textFormmat\("([^"]*)"', block))
            for h in range(1, 25):
                v = vals.get(str(h), '')
                rows.append((day, h, float(v) if v not in ('', '-') else None))
        time.sleep(0.5)   # 서버 부담 완화
    df = pd.DataFrame(rows, columns=['date', 'hour', 'SMP_실적'])
    df['Datetime'] = hour_ending(df['date'], df['hour'])
    return df[['Datetime', 'SMP_실적']]


# ---------------------------------------------------------------- 수요 (data.go.kr)
# (publicDataDetailPk, publicDataHistSn) — 데이터셋 페이지의 '주기성 과거 데이터' 목록에서 확인한 연도별 파일
DEMAND_FILES = {
    2023: ('uddi:e0894814-0822-4a76-9558-e035f905fe7f', '3'),   # ..._20231231
    2024: ('uddi:159ec977-0b24-4550-9308-bc5c851804f2', '2'),   # ..._20241231
    2025: ('uddi:6ade08d2-0014-4d22-b10c-c811e3273c70', ''),    # 최신본(2025)
}


def read_demand_bytes(raw):
    """CSV(cp949/utf-8) 또는 zip 안의 CSV를 DataFrame으로."""
    if raw[:2] == b'PK':
        z = zipfile.ZipFile(io.BytesIO(raw))
        raw = z.read([n for n in z.namelist() if n.lower().endswith('.csv')][0])
    for enc in ('utf-8-sig', 'cp949'):
        try:
            return pd.read_csv(io.StringIO(raw.decode(enc)))
        except UnicodeDecodeError:
            continue
    raise ValueError('unknown encoding')


def fetch_demand():
    op = opener()
    frames = []
    for year, (detail_pk, hist_sn) in DEMAND_FILES.items():
        q = {'publicDataPk': '15065266', 'publicDataDetailPk': detail_pk, 'fileDetailSn': '1', 'dataNm': 'x'}
        if hist_sn:
            q['publicDataHistSn'] = hist_sn
        meta = json.loads(op.open('https://www.data.go.kr/tcs/dss/selectFileDataDownload.do?'
                                  + urllib.parse.urlencode(q)).read().decode('utf-8'))
        raw = op.open('https://www.data.go.kr/cmm/cmm/fileDownload.do?'
                      + urllib.parse.urlencode({'atchFileId': meta['atchFileId'], 'fileDetailSn': '1', 'dataNm': 'x'})).read()
        df = read_demand_bytes(raw)
        df = df.rename(columns={df.columns[0]: 'date'})
        long = df.melt(id_vars='date', var_name='h', value_name='전국_수요_실적')
        long['hour'] = long['h'].astype(str).str.extract(r'^(\d+)')[0].astype(int)   # '1시' / '1:00' / '24:00:00'
        long['Datetime'] = hour_ending(long['date'], long['hour'])
        got = sorted(pd.to_datetime(long['date']).dt.year.unique().tolist())
        if got != [year]:
            sys.exit(f'[demand] {year} 파일인데 연도 {got} — 공개본 구성이 바뀌었는지 확인 필요')
        frames.append(long[['Datetime', '전국_수요_실적']])
        time.sleep(0.5)
    return pd.concat(frames, ignore_index=True)


# ---------------------------------------------------------------- 검증 + 저장
def check_and_save(df, name, col):
    df = df.sort_values('Datetime').reset_index(drop=True)
    expect = pd.date_range(pd.Timestamp(START) + pd.Timedelta(hours=1), pd.Timestamp(END) + pd.Timedelta(days=1), freq='h')
    missing = expect.difference(df['Datetime'])
    dup = int(df['Datetime'].duplicated().sum())
    nan = int(df[col].isna().sum())
    print(f'[{name}] rows={len(df)} expected={len(expect)} missing={len(missing)} dup={dup} NaN={nan} '
          f'range={df.Datetime.min()} ~ {df.Datetime.max()} min={df[col].min()} max={df[col].max()}')
    if len(missing) or dup or nan:
        sys.exit(f'[{name}] 누락/중복/결측 발견 — 보간하지 않고 중단합니다. 첫 누락: {list(missing[:5])}')
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, name)
    df.assign(Datetime=df['Datetime'].dt.strftime('%Y-%m-%d %H:%M:%S')).to_csv(path, index=False, encoding='utf-8-sig')
    print('  ->', path)


if __name__ == '__main__':
    check_and_save(fetch_smp(), 'smp_land_hourly.csv', 'SMP_실적')
    check_and_save(fetch_demand(), 'demand_national_hourly.csv', '전국_수요_실적')
