# ==============================
# 天気アプリ（Flask）
# 地域を選ぶと天気ページを出す
# 今日の湿度：気象庁（AMeDAS）
# 週間の天気：気象庁（forecast）  (東部の週間気温がないためOpen-Meteoを使う)
# 週間の最低/最高気温：Open-Meteo（座標から数値）
# ==============================

#道具箱を使えるようにする
from flask import Flask, request, render_template_string
import requests
from datetime import datetime

#このファイルを使って Flask アプリを作る
app = Flask(__name__)

# 天気の番号（コード）を日本語にする表
WEATHER_CODE_MAP = {
    "100": "晴れ",
    "101": "晴れ時々くもり",
    "110": "晴れのちくもり",
    "111": "晴れのちくもり",
    "200": "くもり",
    "201": "くもり時々晴れ",
    "202": "くもりのち晴れ",
    "203": "くもりのち雨",
    "211": "晴れ時々くもり",
    "300": "雨",
    "301": "雨時々晴れ",
    "302": "雨のちくもり",
    "313": "雨のち晴れ",
    "400": "雪",
}

WEATHER_ICON_MAP = {
    "晴れ": "☀️",
    "雨": "🌧️",
    "雪": "❄️",
    "くもり": "☁️",
    "くもり時々晴れ": "☁️↔️☀️",
    "くもりのち晴れ": "☁️➡️☀️",
    "くもりのち雨": "☁️➡️🌧️",
    "晴れ時々くもり": "☀️↔️☁️",
    "晴れのちくもり": "☀️➡️☁️",
    "雨時々晴れ": "🌧️↔️☀️",
    "雨のちくもり": "🌧️➡️☁️",
    "雨のち晴れ": "🌧️➡️☀️",
}

def weather_with_icon(text: str) -> str:
    icon = WEATHER_ICON_MAP.get(text, "")
    if icon:
        return f"{text} {icon}"
    return text

# 天気コードを日本語にする（なければ「不明(コード)」）
def weather_text(code_str: str) -> str:
    return WEATHER_CODE_MAP.get(code_str, f"不明({code_str})")

# 温度がないときは「未発表」、あるときは「x度」
def show_temp(x) -> str:
    if x == "" or x is None:
        return "未発表"
    return f"{x}度"

# 湿度をざっくり言葉にする
def humidity_code(h) -> str:
    if h is None:
        return "不明"
    if h <= 40:
        return "乾燥"
    if h <= 60:
        return "ちょうどいい"
    if h <= 80:
        return "湿っぽい"
    return "かなり湿っぽい"

# JSONの中から「名前が合うエリア」を探す
def find_area_by_name(areas, area_want: str):
    """
    area_want に一致する（または含む） area.name を持つ要素を返す
    見つからなければ None
    """
    for a in areas:
        name = a.get("area", {}).get("name", "")
        if name == area_want or area_want in name:
            return a
    return None

# "YYYYMMDDHHMM" を "YYYY-MM-DD HH:MM" にする（見やすくする）
def format_amedas_key(k: str) -> str:
    return f"{k[0:4]}-{k[4:6]}-{k[6:8]} {k[8:10]}:{k[10:12]}"

#「地域 → 湿度観測に使う都市名」
# AMeDAS は「観測所（地点）」が必要なので、代表都市を決めておく
AREA_HUMIDITY_CITY = {
    "東京": "東京",
    "大阪": "大阪",
    "愛知西部": "名古屋",
    "愛知東部": "豊橋",
}


def find_point_code(table: dict, city: str) -> dict:
    """
    amedastable.json（観測所一覧）から city に合う観測所コードを探す

    返り値は必ず dict（形を固定）にする：
      見つかった: {"ok": True, "code": "47662", "candidates": []}
      見つからない: {"ok": False, "code": None, "candidates": [候補...]}
      (返り値の形を毎回同じにするため)
    """
    city = (city or "").strip()

    #完全一致（いちばん確実）
    for code, info in table.items():
        kj = (info.get("kjName") or "").strip()
        if kj == city:
            return {"ok": True, "code": code, "candidates": []}

    #部分一致（ゆるく探す）
    for code, info in table.items():
        kj = (info.get("kjName") or "").strip()
        if city and (city in kj or kj in city):
            return {"ok": True, "code": code, "candidates": []}

    #候補づくり（雑にそれっぽい候補を10個まで出す）
    candidates = []
    first = city[0] if city else ""
    if first:
        for _code, info in table.items(): ## _code は今回は使わないので _ を付けている
            kj = (info.get("kjName") or "").strip()
            if first in kj:
                candidates.append(kj)
            if len(candidates) >= 10:
                break

    return {"ok": False, "code": None, "candidates": candidates}

# 最新の時刻を取る
# 観測所コードを探す
# 3時間ごとのデータURLを作る
# 最新の湿度を読む
def get_today_humidity(area: str): # 今日の湿度（最新）を取る

    #最新観測時刻（最大10秒待つ） ---
    latest_iso = requests.get(
        "https://www.jma.go.jp/bosai/amedas/data/latest_time.txt",
        timeout=10
    ).text.strip()

    latest_dt = datetime.fromisoformat(latest_iso)

    #観測所一覧を取る
    res = requests.get(
        "https://www.jma.go.jp/bosai/amedas/const/amedastable.json",
        timeout=10
    )
    #失敗したら例外（debug で気づきやすい）
    res.raise_for_status()
    table = res.json()

    city = AREA_HUMIDITY_CITY.get(area, "名古屋")

    #観測所コードを探す
    result = find_point_code(table, city)
    if not result["ok"]:
        candidates = result["candidates"]
        return None, f"観測所が見つかりません（候補: {candidates}）", latest_dt.date()

    point_code = result["code"]

    #3時間ごとのJSONに合わせて時刻を丸める
    hh = (latest_dt.hour // 3) * 3
    ymd = latest_dt.strftime("%Y%m%d")

    url = f"https://www.jma.go.jp/bosai/amedas/data/point/{point_code}/{ymd}_{hh:02d}.json"

    #観測データを取る（失敗すると .json() で死ぬので防ぐ）
    resp = requests.get(url, timeout=10)
    resp.raise_for_status()
    point_json = resp.json()

    #最新のキーを選んで湿度を取り出す 
    latest_key = sorted(point_json.keys())[-1]  # 最後 = 最新
    humidity = point_json[latest_key].get("humidity", [None])[0]

    obs_time = format_amedas_key(latest_key)

    return humidity, obs_time, latest_dt.date()


# 週間の最低/最高気温：Open-Meteo（座標で取れる）
AREA_COORDS = {
    "東京": (35.6895, 139.6917),      # 東京
    "大阪": (34.6937, 135.5023),      # 大阪
    "愛知西部": (35.1815, 136.9066),  # 名古屋付近
    "愛知東部": (34.7692, 137.3915),  # 豊橋付近
}


def get_weekly_temps_openmeteo(lat: float, lon: float):
    """
    Open-Meteo から7日分の最低/最高気温を取得する
    ※ ここは「気温（数値）」専用で使う（天気は気象庁のまま）
    """
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": lat,
        "longitude": lon,
        "daily": "temperature_2m_min,temperature_2m_max",
        "timezone": "Asia/Tokyo",
        "forecast_days": 7,
    }
    resp = requests.get(url, params=params, timeout=10)
    resp.raise_for_status()
    js = resp.json()

    daily = js.get("daily", {})
    dates = daily.get("time", [])
    tmin = daily.get("temperature_2m_min", [])
    tmax = daily.get("temperature_2m_max", [])
    return dates, tmin, tmax


# 気象庁 forecast から「週間の天気」を取る
# weathers（日本語文）があればそれを優先
# なければ weatherCodes を使って code:xxx にして返す
def find_week_weather_map(data, area: str) -> dict:
    """
    週間の天気を dict にする：
      {"2026-02-11": "くもり時々晴れ", ...}
    もし codes しか無い場合：
      {"2026-02-11": "code:101", ...}
    """
    for item in data:
        for ts in item.get("timeSeries", []):
            td = ts.get("timeDefines")
            if not (isinstance(td, list) and len(td) >= 7):
                continue

            areas = ts.get("areas", [])
            if not areas:
                continue

            target = find_area_by_name(areas, area) or areas[0]

            weathers = target.get("weathers")
            codes = target.get("weatherCodes")

            if isinstance(weathers, list) and len(weathers) >= 7:
                wmap = {}
                for d, w in zip(td, weathers):
                    wmap[d[:10]] = w if w not in ("", None) else "天気なし"
                return wmap

            if isinstance(codes, list) and len(codes) >= 7:
                cmap = {}
                for d, c in zip(td, codes):
                    cmap[d[:10]] = f"code:{c}" if c not in ("", None) else "天気なし"
                return cmap

    return {}

# HTML（画面）
HOME = """
<!doctype html>
<html lang="ja">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>地域選択</title>
  <style>
    :root{
      --bg1:#eef2ff;
      --bg2:#f8fafc;
      --card:#ffffff;
      --primary:#111827;
      --primary-soft:#1f2937;
      --text:#111827;
      --muted:#6b7280;
      --line:#e5e7eb;
      --shadow: 0 20px 40px rgba(0,0,0,.08);
      --radius: 20px;
    }
    *{ box-sizing:border-box; }
    body{
      margin:0;
      min-height:100vh;
      font-family: system-ui, -apple-system, BlinkMacSystemFont, sans-serif;
      color: var(--text);
      background:
        radial-gradient(1200px 600px at 10% 0%, #e0e7ff 0%, transparent 60%),
        radial-gradient(1000px 600px at 90% 20%, #dbeafe 0%, transparent 55%),
        linear-gradient(180deg, var(--bg1), var(--bg2));
    }
    .wrap{
      min-height:100vh;
      display:flex;
      align-items:center;
      justify-content:center;
      padding: 24px 16px;
    }
    .card{
      width:100%;
      max-width: 760px;
      background: var(--card);
      border-radius: var(--radius);
      box-shadow: var(--shadow);
      padding: 28px;
      text-align:center;
    }
    h1{
      margin: 0 0 6px;
      font-size: 30px;
      letter-spacing: .3px;
    }
    .subtitle{
      margin-bottom: 22px;
      font-size: 14px;
      color: var(--muted);
    }
    .btns{
      display:grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 14px;
      margin-top: 12px;
    }
    .btn{
      display:flex;
      align-items:center;
      justify-content:center;
      gap:10px;
      padding: 16px 18px;
      border-radius: 16px;
      font-size: 18px;
      font-weight: 800;
      text-decoration:none;
      color: white;
      background: linear-gradient(180deg, var(--primary), var(--primary-soft));
      box-shadow: 0 10px 20px rgba(0,0,0,.15);
      transition: transform .08s ease, box-shadow .2s ease, filter .2s ease;
    }
    .btn:hover{
      transform: translateY(-2px);
      box-shadow: 0 16px 28px rgba(0,0,0,.2);
      filter: brightness(1.05);
    }
    .btn:active{
      transform: translateY(0);
      box-shadow: 0 8px 14px rgba(0,0,0,.18);
    }
    .footer{
      margin-top: 22px;
      font-size: 12px;
      color: var(--muted);
    }
    @media (max-width: 640px){
      h1{ font-size: 24px; }
      .btns{ grid-template-columns: 1fr; }
      .btn{ font-size: 16px; padding: 14px; }
    }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      <h1>地域を選択</h1>
      <div class="subtitle">見たい地域をクリックしてください</div>

      <div class="btns">
        <a class="btn" href="/weather?area=東京">東京（関東）</a>
        <a class="btn" href="/weather?area=大阪">大阪（関西）</a>
      </div>

      <div style="margin-top:22px;">
        <div style="font-size:14px;color:#6b7280;margin-bottom:10px;">
          愛知・名古屋エリア
        </div>
        <div class="btns">
          <a class="btn" href="/weather?area=愛知西部">愛知（西部・名古屋）</a>
          <a class="btn" href="/weather?area=愛知東部">愛知（東部・豊橋）</a>
        </div>
      </div>

      <div class="footer">
        天気・湿度：気象庁（JMA） / 気温：Open-Meteo
      </div>
    </div>
  </div>
</body>
</html>
"""

PAGE = """
<!doctype html>
<html lang="ja">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>天気</title>
  <style>
    :root{
      --bg:#f6f7fb;
      --card:#ffffff;
      --text:#111827;
      --muted:#6b7280;
      --line:#e5e7eb;
      --shadow: 0 10px 24px rgba(0,0,0,.06);
      --shadow2: 0 4px 12px rgba(0,0,0,.05);
      --radius: 16px;
      --primary:#111827;
      --primary2:#1f2937;
    }
    *{ box-sizing:border-box; }
    body{
      margin:0;
      font-family: system-ui, -apple-system, BlinkMacSystemFont, sans-serif;
      color: var(--text);
      background:
        radial-gradient(1200px 600px at 10% 0%, #e0e7ff 0%, transparent 60%),
        radial-gradient(1000px 600px at 90% 20%, #dbeafe 0%, transparent 55%),
        var(--bg);
      line-height:1.6;
    }
    .container{
      max-width: 980px;
      margin: 0 auto;
      padding: 24px 16px 40px;
    }
    .topbar{
      display:flex;
      justify-content:space-between;
      align-items:flex-end;
      gap:12px;
      margin-bottom:14px;
    }
    h1{
      margin:0;
      font-size:26px;
      letter-spacing:.2px;
    }
    .badge{
      font-size:12px;
      color: var(--muted);
      background:#fff;
      border:1px solid var(--line);
      padding:6px 10px;
      border-radius:999px;
      box-shadow: var(--shadow2);
      white-space:nowrap;
    }
    .card{
      background: var(--card);
      border:1px solid var(--line);
      border-radius: var(--radius);
      box-shadow: var(--shadow2);
      padding:16px;
      margin-bottom:14px;
    }
    .row{
      display:flex;
      gap:10px;
      flex-wrap:wrap;
      align-items:center;
    }
    .btn{
      display:inline-flex;
      align-items:center;
      justify-content:center;
      padding:10px 14px;
      border-radius:12px;
      border:1px solid var(--line);
      background:#fff;
      color:var(--text);
      text-decoration:none;
      font-weight:800;
      box-shadow: var(--shadow2);
      transition: transform .08s ease, box-shadow .2s ease, filter .2s ease;
    }
    .btn:hover{ transform: translateY(-1px); filter: brightness(1.02); }
    .btn:active{ transform: translateY(0); }
    .btn.ghost{
      background: transparent;
      border-style: dashed;
      color: var(--muted);
      box-shadow:none;
    }
    .btn-update{
      padding: 14px 22px;
      font-size: 16px;
      font-weight: 600;
    }
    h2{ margin:0 0 10px; font-size:18px; }
    .muted{ color: var(--muted); font-size:12px; }

    .humidity-wrap{ text-align:center; }
    .humidity-title{ font-size:20px; color:#666; margin-bottom:10px; }
    .humidity-value{ font-size:72px; font-weight:700; line-height:1; }
    .humidity-status{ font-size:22px; margin-top:8px; color:#333; }
    .humidity-time{ font-size:14px; color:#777; margin-top:14px; }

    table{
      width:100%;
      border-collapse: separate;
      border-spacing:0;
      overflow:hidden;
      border:1px solid var(--line);
      border-radius:14px;
      background:#fff;
    }
    th, td{
      padding:12px;
      border-bottom:1px solid var(--line);
      font-size:14px;
      text-align:left;
      white-space:nowrap;
    }
    th{
      background:#f9fafb;
      font-size:12px;
      color: var(--muted);
      letter-spacing:.06em;
    }
    tr:last-child td{ border-bottom:none; }
    tbody tr:hover td{ background:#fafafa; }

    @media (max-width: 640px){
      h1{ font-size:22px; }
    }
  </style>
</head>

<body>
  <div class="container">

    <div class="topbar">
      <h1>{{ area }} の天気</h1>
      <div class="badge">気温データ: {{ used_area_name }}</div>
    </div>

    <div class="card">
      <div class="row">
        <a class="btn" href="/weather?area=東京">東京</a>
        <a class="btn" href="/weather?area=大阪">大阪</a>
        <a class="btn" href="/weather?area=愛知西部">愛知（西部）</a>
        <a class="btn" href="/weather?area=愛知東部">愛知（東部）</a>
        <a class="btn ghost" href="/">地域選択へ</a>
      </div>
    </div>

    <div class="card">
      <div class="row" style="justify-content: space-between; width:100%;">
        <div style="width:140px;"></div>

        <div class="humidity-wrap">
          <div class="humidity-title">今日の湿度</div>

          <div>
            <span class="humidity-value">{{ humidity }}</span>
            <span class="humidity-unit">%</span>
          </div>

          <div class="humidity-status">{{ h_code }}</div>

          <div class="humidity-time">
            観測時刻: {{ obs_time }}
          </div>
        </div>

        <form method="post" action="/refresh" style="margin:0; width:140px; text-align:right;">
          <input type="hidden" name="area" value="{{ area }}">
          <button class="btn btn-update" type="submit">更新</button>
        </form>
      </div>
    </div>

    <div class="card">
      <h2>明日から7日（今日を除く）</h2>
      <table>
        <thead>
          <tr>
            <th>日付</th>
            <th>天気</th>
            <th>最低</th>
            <th>最高</th>
          </tr>
        </thead>
        <tbody>
          {% for r in rows %}
          <tr>
            <td>{{ r.day }}</td>
            <td>{{ r.weather }}</td>
            <td>{{ r.tmin }}</td>
            <td>{{ r.tmax }}</td>
          </tr>
          {% endfor %}
        </tbody>
      </table>
    </div>

    <div class="muted">
      天気・湿度: 気象庁（JMA） / 週間気温: Open-Meteo
    </div>

  </div>
</body>
</html>
"""



# 画面に出すデータをまとめて作る（ここがメイン）
# 気象庁：天気
# Open-Meteo：最低/最高気温
# AMeDAS：今日の湿度
# それを rows（表）にして返す
def build_rows(area: str):

    # 気象庁 forecast の都道府県コード
    JMA_FORECAST_CODES = {
        "東京": "130000",
        "大阪": "270000",
        "愛知西部": "230000",
        "愛知東部": "230000",
    }
    code = JMA_FORECAST_CODES.get(area, "230000")
    forecast_url = f"https://www.jma.go.jp/bosai/forecast/data/forecast/{code}.json"

    # 気象庁の週間天気（文 or code）
    resp = requests.get(forecast_url, timeout=10)
    resp.raise_for_status()
    data = resp.json()

    # Open-Meteo は座標で取る（地域ごとに代表地点）
    lat, lon = AREA_COORDS.get(area, AREA_COORDS["愛知西部"])
    dates, temps_min, temps_max = get_weekly_temps_openmeteo(lat, lon)

    # 気象庁の天気は「愛知西部/愛知東部」ではなく「西部/東部」表記のことがあるので調整
    if area == "愛知西部":
        jma_area = "西部"
    elif area == "愛知東部":
        jma_area = "東部"
    else:
        jma_area = area

    weather_map = find_week_weather_map(data, jma_area)

    # 画面に「気温データの取得元」として表示する文字
    used_area_name = f"Open-Meteo ({area})"

    # Open-Meteo のデータが取れなかったら、ここでエラー扱いにする
    if not dates or not temps_min or not temps_max:
        return None, None, None, None, area, used_area_name

    # 今日の湿度（AMeDAS）
    humidity, obs_time, today_date = get_today_humidity(area)
    h_code = humidity_code(humidity)

    # 明日から7日分（今日を除く）を rows に詰める
    rows = []
    for i in range(min(len(dates), len(temps_min), len(temps_max))):
        day_date = datetime.fromisoformat(dates[i]).date()

        # 今日と同じ日・過去は表示しない
        if day_date <= today_date:
            continue

        day = day_date.isoformat()

        # 天気：weathers があればそれ、なければ code:xxx を日本語に変換
        raw_weather = weather_map.get(day, "天気なし")
        if raw_weather.startswith("code:"):
            code_str = raw_weather.replace("code:", "")
            weather = weather_text(code_str)
        else:
            weather = raw_weather

        weather = weather_with_icon(weather)

        rows.append({
            "day": day,
            "weather": weather,
            "tmin": show_temp(temps_min[i]),
            "tmax": show_temp(temps_max[i]),
        })

        if len(rows) == 7:
            break

    return rows, humidity, obs_time, h_code, area, used_area_name


# URLと関数を結ぶ
# GET  = ページを見たい
# POST = 何かを送った（ボタンを押した）
@app.get("/")
def home():
    # トップページ（地域選択）
    # URL が「/」のときに、この関数が動く  例：http://localhost:5000/
    return render_template_string(HOME)


@app.get("/weather")
def weather_page():
    # 天気を表示するページ
    
    # URL の ?area=東京 みたいな値を受け取る
    area = request.args.get("area", "愛知西部")

    # 天気,気温,湿度をまとめて作る
    rows, humidity, obs_time, h_code, area, used_area_name = build_rows(area)

    if rows is None:
        return "週間データが見つかりません", 500

    return render_template_string(
        PAGE,
        rows=rows,
        humidity=humidity,
        obs_time=obs_time,
        h_code=h_code,
        area=area,
        used_area_name=used_area_name,
    )


@app.post("/refresh")
def refresh():
    # 「更新」ボタンが押されたときに動く
    area = request.form.get("area", "愛知西部")

    # 最新データをもう一回取り直す
    rows, humidity, obs_time, h_code, area, used_area_name = build_rows(area)

    if rows is None:
        return "週間データが見つかりません", 500

    return render_template_string(
        PAGE,
        rows=rows,
        humidity=humidity,
        obs_time=obs_time,
        h_code=h_code,
        area=area,
        used_area_name=used_area_name,
    )

# このファイルが主役のときだけ動く
# このファイルを直接実行したときだけ、下の処理を動かす
if __name__ == "__main__": 
    # http://localhost:5000/
    app.run(host="127.0.0.1", port=5000, debug=True)