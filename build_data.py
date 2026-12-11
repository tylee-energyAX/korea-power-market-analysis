# -*- coding: utf-8 -*-
"""
전력시장 분석 대시보드 — 사전 집계 스크립트 / Pre-aggregation for the dashboard
data/ 의 공개 데이터 CSV 2종(scripts/fetch_data.py 산출)을 읽어 dashboard_data.js 를 만든다.

원칙:
- 값을 지어내지 않는다. 파일 실측만 집계한다.
- 단위를 명시하고 섞지 않는다: 전국 전력수요 = MWh(발전단), SMP = 원/kWh.
- 결측·0값을 임의 보간하지 않는다(SMP 0원 시간은 공표값 그대로).
- 시간대 KST. 원본 시각은 구간 끝 기준(01:00 = 00:00~01:00, 24시 = 익일 00:00).
  → 연/월/요일/계절은 '구간 시작 시각'(Datetime − 1시간)으로 부여한다. 그래야 12/31 24시가 다음 해로 넘어가지 않는다.
집계 정의:
- 차트 A 전력수요 = 월 '합계'(에너지, MWh). SMP = 월 '평균'.
- 계절 = 전력수요 관점 4계절(봄3-5/여름6-8/가을9-11/겨울12-2), 하계/동계 피크 강조.
- 주간 = 요일별 프로파일(월~일). 평일/휴일은 요일 기준(공휴일 미반영).
- 계절/요일 프로파일 기준연도 = 데이터가 12개월 모두 있는 완전 연도.
"""
import pandas as pd, os, json, math

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, 'data')

def rd(name):
    return pd.read_csv(os.path.join(DATA, name), encoding='utf-8-sig')

def jnum(x):
    """JSON 안전 숫자: NaN/inf -> None."""
    if x is None: return None
    try:
        f = float(x)
        if math.isnan(f) or math.isinf(f): return None
        return round(f, 4)
    except (TypeError, ValueError):
        return None

# ---------- load ----------
demand = rd('demand_national_hourly.csv')   # Datetime, 전국_수요_실적 [MWh]
smp    = rd('smp_land_hourly.csv')          # Datetime, SMP_실적 [원/kWh]

for d in (demand, smp):
    d['dt'] = pd.to_datetime(d['Datetime'])                 # 구간 끝 시각(원본 표기, 표시용)
    start = d['dt'] - pd.Timedelta(hours=1)                 # 구간 시작 시각(달력 속성 부여용)
    d['year'] = start.dt.year
    d['month'] = start.dt.month
    d['dow'] = start.dt.dayofweek                           # 0=월 ... 6=일
    d['season'] = d['month'].map(lambda m: '봄' if 3<=m<=5 else '여름' if 6<=m<=8 else '가을' if 9<=m<=11 else '겨울')

YEARS = sorted(demand['year'].unique().tolist())
FULL_YEARS = [y for y in YEARS if demand.loc[demand['year']==y, 'month'].nunique() == 12]   # 완전 연도

# 병합(시간축 조인) — 계절/요일 공용
base = demand[['dt','year','month','dow','season','전국_수요_실적']].copy()
base = base.merge(smp[['dt','SMP_실적']], on='dt', how='left')

# ---------- 차트 A: 연도별 · 월별 ----------
chartA = {}
for y in YEARS:
    dm = demand[demand['year']==y].groupby('month')['전국_수요_실적'].sum()
    sm = smp[smp['year']==y].groupby('month')['SMP_실적'].mean()
    months = list(range(1,13))
    chartA[str(y)] = {
        'months': months,
        'demand': [jnum(dm.get(m)) if m in dm.index else None for m in months],   # MWh 합
        'smp': [jnum(sm.get(m)) if m in sm.index else None for m in months],      # 원/kWh 평균
        'last_month': int(demand[demand['year']==y]['month'].max()),           # 부분월 표시용
    }

# ---------- 상세: 연도별(연간 집계) ----------
annual = {'years': [str(y) for y in YEARS], 'demand_total':[],
          'smp_avg':[], 'smp_min':[], 'smp_max':[], 'partial':[]}
for y in YEARS:
    annual['demand_total'].append(jnum(demand[demand['year']==y]['전국_수요_실적'].sum()))  # MWh
    sy = smp[smp['year']==y]['SMP_실적']
    annual['smp_avg'].append(jnum(sy.mean()))                                            # 원/kWh
    annual['smp_min'].append(jnum(sy.min()))
    annual['smp_max'].append(jnum(sy.max()))
    annual['partial'].append(y not in FULL_YEARS)

# ---------- 상세: 계절별(완전 연도 기준) ----------
season_order = ['봄','여름','가을','겨울']
bf = base[base['year'].isin(FULL_YEARS)]
basis = f"{FULL_YEARS[0]}~{FULL_YEARS[-1]}"
seasonal = {'labels': season_order, 'basis': basis,
            'demand_avg':[], 'smp_avg':[], 'smp_min':[], 'smp_max':[]}
for s in season_order:
    sub = bf[bf['season']==s]
    seasonal['demand_avg'].append(jnum(sub['전국_수요_실적'].mean()))   # 시간당 평균 MWh/h
    seasonal['smp_avg'].append(jnum(sub['SMP_실적'].mean()))
    seasonal['smp_min'].append(jnum(sub['SMP_실적'].min()))
    seasonal['smp_max'].append(jnum(sub['SMP_실적'].max()))

# ---------- 상세: 요일별 프로파일 + 평일/휴일 ----------
dow_labels = ['월','화','수','목','금','토','일']
weekday = {'labels': dow_labels, 'basis': basis,
           'demand_avg':[], 'smp_avg':[], 'smp_min':[], 'smp_max':[]}
for i in range(7):
    sub = bf[bf['dow']==i]
    weekday['demand_avg'].append(jnum(sub['전국_수요_실적'].mean()))   # 시간당 평균 MWh/h
    weekday['smp_avg'].append(jnum(sub['SMP_실적'].mean()))
    weekday['smp_min'].append(jnum(sub['SMP_실적'].min()))
    weekday['smp_max'].append(jnum(sub['SMP_실적'].max()))

wd = bf[bf['dow']<=4]; we = bf[bf['dow']>=5]
weekend = {
    'basis': f"{basis} · 요일 기준(공휴일 미반영)",
    '평일': {'demand_avg': jnum(wd['전국_수요_실적'].mean()), 'smp_avg': jnum(wd['SMP_실적'].mean())},
    '휴일': {'demand_avg': jnum(we['전국_수요_실적'].mean()), 'smp_avg': jnum(we['SMP_실적'].mean())},
}

# ---------- 하이라이트: 최고/최저 발생 시점(전체 시간범위) ----------
def hi(df, col, unit):
    s = df[['dt', col]].dropna()
    mx = s.loc[s[col].idxmax()]
    mn = s.loc[s[col].idxmin()]
    fmt = lambda r: {'datetime': pd.Timestamp(r['dt']).strftime('%Y-%m-%d %H:%M'), 'value': jnum(r[col])}
    return {'unit': unit, 'max': fmt(mx), 'min': fmt(mn)}

highlights = {
    'smp': hi(smp, 'SMP_실적', '원/kWh'),
    'demand': hi(demand, '전국_수요_실적', 'MWh'),
}
smp_zero_hours = int((smp['SMP_실적'] == 0).sum())

# ---------- meta / 데이터 상태 ----------
def rng(df):
    return [pd.Timestamp(df['dt'].min()).strftime('%Y-%m-%d %H:%M'), pd.Timestamp(df['dt'].max()).strftime('%Y-%m-%d %H:%M')]

meta = {
    'years': [str(y) for y in YEARS],
    'default_year': str(YEARS[-1]),
    'full_years': [str(y) for y in FULL_YEARS],
    'units': {'demand':'MWh (발전단)', 'smp':'원/kWh'},
    'season_def': '전력수요 관점 4계절: 봄 3~5월 / 여름 6~8월(하계피크) / 가을 9~11월 / 겨울 12~2월(동계피크)',
    'ranges': {'전국 전력수요': rng(demand), 'SMP(육지)': rng(smp)},
    'notes': [
        '전국 전력수요: 공공데이터포털 「한국전력거래소_시간별 전국 전력수요량」(발전단 기준, 육지+제주, 수요예측용 잠정자료). 단위 MWh.',
        'SMP: 한국전력거래소 전력통계정보시스템(EPSIS) 육지 시간별 SMP. 단위 원/kWh.',
        '시각은 구간 끝 기준입니다(예: 14:00 = 13:00~14:00, 24시 = 익일 00:00). 연·월·요일은 구간 시작 시각으로 집계합니다.',
        f'SMP 0원 시간 {smp_zero_hours}개는 공표값 그대로이며 보간하지 않았습니다.',
        '결측·0값은 임의 보간하지 않습니다. 시간대 KST.',
    ],
}

out = {'meta': meta, 'chartA': chartA,
       'detail': {'annual': annual, 'seasonal': seasonal, 'weekday': weekday, 'weekend': weekend},
       'highlights': highlights}

# file:// 더블클릭 실행에서도 로드되도록 JS 변수로 내보낸다(fetch는 file://에서 막힘).
jspath = os.path.join(BASE, 'dashboard_data.js')
with open(jspath, 'w', encoding='utf-8') as f:
    f.write('window.DASHBOARD_DATA=')
    json.dump(out, f, ensure_ascii=False, separators=(',',':'))
    f.write(';')

print('OK ->', jspath, f'({round(os.path.getsize(jspath)/1024, 1)} KB)')
print('years:', YEARS, '| full_years:', FULL_YEARS, '| SMP 0원 시간:', smp_zero_hours)
