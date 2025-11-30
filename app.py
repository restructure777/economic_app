# app.py
import os
import pandas as pd
from fredapi import Fred
import plotly.express as px
from dash import Dash, html, dcc
from dash.dependencies import Input, Output

# =========================
# FRED API 設定
# =========================
API_KEY = os.environ.get("FRED_API_KEY", "75429115844538b137a230e40e48b11e")  # ←必要に応じてあなたのキーに変更
fred = Fred(api_key=API_KEY)

START_DATE = "2000-01-01"


# -------------------------
# 共通ヘルパー関数
# -------------------------
def fetch_rate_panel(series_dict, start_date=START_DATE):
    """
    series_dict: {"国名": "シリーズID", ...}
    金利（％表記）を取得し、月次（ME = month end）に揃え、
    小数（0.01 = 1%）に変換したうえで欠損補完した DataFrame を返す。
    返り値カラム: ['date', '国1', '国2', ...]
    """
    df = None
    for country, series_id in series_dict.items():
        s = fred.get_series(series_id, observation_start=start_date)
        # 'M' が非推奨なので 'ME'（月末）を使用
        s = s.resample("ME").mean()
        s = s.to_frame(name=country)

        if df is None:
            df = s
        else:
            df = df.join(s, how="outer")

    df = df.sort_index()

    # ％ → 小数
    df = df / 100.0

    # 欠損を前方補完＋後方補完
    df = df.ffill().bfill()

    df.index.name = "date"
    df = df.reset_index()
    return df


def fetch_cpi_yoy_panel(series_dict, start_date=START_DATE):
    """
    CPI総合指数を取得し、前年比インフレ率（％→小数）を計算する。
    返り値カラム: ['date', '国1', '国2', ...]
    """
    df = None
    for country, series_id in series_dict.items():
        s = fred.get_series(series_id, observation_start=start_date)
        s = s.resample("ME").mean()
        s = s.to_frame(name=country)

        if df is None:
            df = s
        else:
            df = df.join(s, how="outer")

    df = df.sort_index()

    # 前年同月比（12か月前との変化率）
    df_yoy = df.pct_change(periods=12)

    # 欠損補完
    df_yoy = df_yoy.ffill().bfill()

    df_yoy.index.name = "date"
    df_yoy = df_yoy.reset_index()
    return df_yoy


# =========================
# 1. データ取得
# =========================

# 短期金利（コール・インターバンクなど）
SHORT_RATE_SERIES = {
    "米国": "EFFR",                  # Federal Funds Effective Rate
    "日本": "IRSTCI01JPM156N",       # Immediate Rates: Call Money, Japan
    "ユーロ圏": "IRSTCI01EZM156N",    # Immediate Rates: Call Money, Euro Area
    "英国": "IRSTCI01GBM156N",       # Immediate Rates: Call Money, UK
}

# 長期金利（10年国債利回り）
LONG_RATE_SERIES = {
    "米国": "DGS10",                 # 10-Year Treasury Constant Maturity, US
    "日本": "IRLTLT01JPM156N",       # Long-Term Government Bond Yields, Japan
    "ユーロ圏": "IRLTLT01EZM156N",     # Long-Term Government Bond Yields, Euro Area
    "英国": "IRLTLT01GBM156N",       # Long-Term Government Bond Yields, UK
}

# CPI インデックス（総合）
CPI_SERIES = {
    "米国": "CPIAUCSL",               # CPI All Items, US
    "日本": "JPNCPIALLMINMEI",        # CPI All Items, Japan
    "ユーロ圏": "CP0000EZ19M086NEST",   # HICP All Items, Euro Area
    "英国": "GBRCPIALLMINMEI",        # CPI All Items, UK
}

# 実際に取得
short_df = fetch_rate_panel(SHORT_RATE_SERIES)
long_df = fetch_rate_panel(LONG_RATE_SERIES)
infl_df = fetch_cpi_yoy_panel(CPI_SERIES)

# date 列を datetime に統一
short_df["date"] = pd.to_datetime(short_df["date"])
long_df["date"] = pd.to_datetime(long_df["date"])
infl_df["date"] = pd.to_datetime(infl_df["date"])

# =========================
# 年月スライダー用の軸を作成（スライダーは年表示のみ）
# =========================
# 3つのデータフレームの date をまとめて、ユニークな月リストを作る
all_dates = pd.Index(
    sorted(
        set(short_df["date"]) |
        set(long_df["date"]) |
        set(infl_df["date"])
    )
)

min_idx = 0
max_idx = len(all_dates) - 1

# スライダー上には「年」だけ表示するマークを作成
# 各年の最初の月にだけラベルを付ける
year_marks = {}
seen_years = set()
for i, dt in enumerate(all_dates):
    y = dt.year
    if y not in seen_years:
        year_marks[i] = str(y)
        seen_years.add(y)


# =========================
# 2. Dash アプリ
# =========================
app = Dash(__name__)
server = app.server  # Heroku 用

app.layout = html.Div(
    style={"maxWidth": "1100px", "margin": "0 auto", "fontFamily": "sans-serif"},
    children=[
        html.H2("日米欧英マクロ指標ダッシュボード", style={"textAlign": "center"}),

        html.Div(
            [
                html.Label("表示期間（年）"),
                dcc.RangeSlider(
                    id="date-range",
                    min=min_idx,
                    max=max_idx,
                    step=1,
                    value=[min_idx, max_idx],  # 初期値：全期間
                    marks=year_marks,          # 年のみ表示
                    allowCross=False,
                ),
            ],
            style={"marginBottom": "30px"},
        ),

        dcc.Tabs(
            id="tab",
            value="short",
            children=[
                dcc.Tab(label="短期金利", value="short"),
                dcc.Tab(label="長期金利（10年）", value="long"),
                dcc.Tab(label="インフレ率（前年比）", value="inflation"),
            ],
        ),

        dcc.Graph(id="main-graph"),
    ],
)


# =========================
# 3. グラフ更新コールバック
# =========================
@app.callback(
    Output("main-graph", "figure"),
    Input("tab", "value"),
    Input("date-range", "value"),
)
def update_graph(tab, date_range):
    start_idx, end_idx = date_range

    # スライダーのインデックス → 実際の開始・終了日（年月）
    start_date = all_dates[start_idx]
    end_date = all_dates[end_idx]

    # タブに応じてデータを選択
    if tab == "short":
        df = short_df.copy()
        title = "短期金利（コール・インターバンクレート等）"
        y_label = "金利"
    elif tab == "long":
        df = long_df.copy()
        title = "長期金利（10年国債利回り）"
        y_label = "金利"
    else:
        df = infl_df.copy()
        title = "インフレ率（消費者物価指数・前年比）"
        y_label = "インフレ率"

    # 日付範囲でフィルタ（中身は月次）
    mask = (df["date"] >= start_date) & (df["date"] <= end_date)
    df = df.loc[mask]

    # ロング形式へ変換（国別に色分け）
    value_cols = [c for c in df.columns if c not in ["date"]]
    df_long = df.melt(
        id_vars=["date"],
        value_vars=value_cols,
        var_name="国",
        value_name="値",
    )

    # グラフ作成
    fig = px.line(
        df_long,
        x="date",
        y="値",
        color="国",
        title=title,
    )

    fig.update_layout(
        width=1000,
        height=500,
        font={"size": 16},
        legend_title_text="国",
    )
    fig.update_yaxes(tickformat="%", title=y_label)
    fig.update_xaxes(tickformat="%Y-%m", title="年月")  # グラフは月まで表示

    return fig


# =========================
# 4. アプリ起動（Dash v2以降は run_server → run）
# =========================
if __name__ == "__main__":
    app.run(debug=True)
