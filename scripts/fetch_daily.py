#!/usr/bin/env python3
"""Sky 国服每日情报：抓取九游每日攻略 -> 生成 index.html。

数据来源：九游《光·遇》每日任务攻略（转载自“游离今天翻车了吗”，国服）。
  主源：GM 系列《光·遇》M.D每日任务攻略.（约北京时间 10:40-11:30 发布）
  备源：00:00 系列 光·遇【M.D每日任务】季蜡·大蜡·落石点·复刻信息（北京时间 00:00 发布）
发现方式：九游光遇新闻列表 https://www.9game.cn/skygy/news-9-1/（第 1 页找不到就翻第 2 页），
按标题里的当天日期匹配。两个系列内容一致，任选其一即可。

解析不到的字段一律写“待更新”，绝不编造。红石只在性质为红石时才显示；
当天无落石时不写红石一节。季节蜡烛的 4 个详细位置点在来源文章里只有图片，
文本解析不到，所以把那张位置图下载下来附在页面上（assets/seasonal.jpg，
下载失败时只写地图并附原文链接）。00:00 系列文章没有配图，图片只在 GM 系列有。
图片直连九游 CDN（cdn.9game.cn）有时连不上，失败时改走 images.weserv.nl 代理再试。

用法：
  python fetch_daily.py
      抓取今天（北京时间）的情报，生成 index.html（默认写到当前目录）。
  python fetch_daily.py --out /path/to/index.html
      指定输出路径。
  python fetch_daily.py --test-data tests/test_1130.json --date 2026-11-30
      用 JSON 数据直接生成（对照测试，不联网）。
  python fetch_daily.py --parse-file tests/article_gm_1130.txt
      只解析一篇已保存的文章文本并打印 JSON（解析测试，不联网）。
  python fetch_daily.py --article-url https://www.9game.cn/skygy/12238149.html
      直接解析指定文章（手动指定来源时用）。
"""

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime
from urllib.parse import quote, urljoin
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

NEWS_LIST_URLS = [
    "https://www.9game.cn/skygy/news-9-1/",
    "https://www.9game.cn/skygy/news-9-2/",
]
UA = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
MAPS = ["云野", "雨林", "霞谷", "暮土", "禁阁"]
WEEKDAYS = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
ALL_MAPS = set(MAPS)


def log(msg):
    print(f"[fetch_daily] {msg}", flush=True)


def beijing_today():
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    return now.date()


def date_line(d):
    return f"{d.year}年{d.month}月{d.day}日 {WEEKDAYS[d.weekday()]} · 国服"


def fetch(url, tries=3):
    last_err = None
    for i in range(tries):
        try:
            r = requests.get(url, headers=UA, timeout=20)
            r.raise_for_status()
            r.encoding = r.apparent_encoding or "utf-8"
            return r.text
        except Exception as e:
            last_err = e
            log(f"抓取失败（第 {i + 1}/{tries} 次）：{url}：{e}")
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"抓取失败：{url}：{last_err}")


def _article_url(href):
    """列表里的链接是 /news/<id>.html，会重定向到 /skygy/<id>.html；
    直接用 /skygy/ 形式，少一次重定向，更稳定。"""
    url = urljoin("https://www.9game.cn", href)
    m = re.match(r"https://www\.9game\.cn/news/(\d+)\.html", url)
    if m:
        url = f"https://www.9game.cn/skygy/{m.group(1)}.html"
    return url


def _fetch_list(list_url, tries=3):
    """抓新闻列表；如果返回的页面里根本没有“每日任务”（可能是拦截页），重试。"""
    for i in range(tries):
        html = fetch(list_url)
        if "每日任务" in html:
            return html
        log(f"新闻列表内容异常（第 {i + 1}/{tries} 次），没有每日任务链接：{list_url}")
        time.sleep(5 * (i + 1))
    return None


def discover_article(m, d):
    """从新闻列表里找今天的攻略文章。优先 GM 系列，备选 00:00 系列。"""
    gm_pat = re.compile(rf"《光·遇》{m}\.{d}每日任务攻略")
    early_pat = re.compile(rf"光·遇【{m}\.{d}每日任务】")
    gm_url = None
    early_url = None
    for list_url in NEWS_LIST_URLS:
        try:
            html = _fetch_list(list_url)
        except RuntimeError as e:
            log(str(e))
            continue
        if not html:
            continue
        soup = BeautifulSoup(html, "html.parser")
        for a in soup.find_all("a", href=True):
            title = (a.get_text() or "").strip()
            href = a["href"]
            if not title:
                continue
            if gm_pat.search(title) and not gm_url:
                gm_url = _article_url(href)
            elif early_pat.search(title) and not early_url:
                early_url = _article_url(href)
        if gm_url or early_url:
            break
    if gm_url:
        return gm_url, "gm"
    if early_url:
        return early_url, "early"
    return None, None


def article_text(html):
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text("\n")
    # 文章正文在“玩家评论”之前，后面是评论区和相关文章，去掉
    for marker in ("玩家评论", "相关阅读"):
        idx = text.find(marker)
        if idx > 0:
            text = text[:idx]
            break
    lines = [ln.strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    return "\n".join(lines)


HEADER_RE = re.compile(r"[『【][^『』【】\n]{1,16}[』】]")


def split_sections(text):
    """按『…』/【…】小标题把正文切成 {标题: 内容}。"""
    headers = [(m.start(), m.end(), m.group(0)) for m in HEADER_RE.finditer(text)]
    sections = {}
    for i, (s, e, h) in enumerate(headers):
        end = headers[i + 1][0] if i + 1 < len(headers) else len(text)
        body = text[e:end].strip()
        sections.setdefault(h, body)
    return sections


def find_section(sections, keyword):
    # 优先精确匹配（去掉括号后等于关键词）：页面标题里常有【11.30每日任务】，
    # 不能让它抢走真正的『每日任务』小节
    for header, body in sections.items():
        if header.strip("『』【】") == keyword:
            return body
    for header, body in sections.items():
        if keyword in header:
            return body
    return None


def clean(s):
    return s.replace("*", "").strip() if s else s


def parse_shard(section):
    """返回：None=今天无落石（不写红石一节）；dict=红石；"UNKNOWN"=解析失败。"""
    if section is None:
        return "UNKNOWN"
    if "今日无落石" in section:
        return None
    loc_m = re.search(r"位置[:：]\s*([^，,。\n]{1,20})", section)
    kind_m = re.search(r"性质[:：]\s*(红石|黑石)", section)
    times = re.findall(r"(\d{1,2}:\d{2})\s*[-~–—]\s*(\d{1,2}:\d{2})", section)
    if kind_m and kind_m.group(1) == "黑石":
        log("今天是黑石落石，按页面规则不显示红石一节")
        return None
    if kind_m and kind_m.group(1) == "红石" and loc_m and times:
        location = clean(loc_m.group(1))
        time_list = [f"{a}–{b}" for a, b in times]
        return {"location": location, "kind": "红石", "times": time_list}
    return "UNKNOWN"


def parse_tasks(section):
    if section is None:
        return None
    # 任务名在「」里；00:00 系列会把任务名拆成多行（「 / 名字 / 」各占一行），
    # 所以用 DOTALL 在整个小节里找，不按行处理。任务名里不含空格，顺手去掉换行。
    tasks = []
    for m in re.finditer(r"「([^」]{2,60})」", section, re.DOTALL):
        name = re.sub(r"\s+", "", m.group(1))
        name = clean(name)
        if name and name not in tasks:
            tasks.append(name)
        if len(tasks) >= 4:
            break
    if len(tasks) < 4:
        log(f"每日任务只解析到 {len(tasks)} 条（需要 4 条）：{tasks}")
        return None
    return tasks[:4]


def parse_seasonal(section):
    if section is None:
        return None
    for name in MAPS:
        if name in section:
            return name
    return None


def parse_big_candles(section):
    if section is None:
        return None
    found = []
    for name in MAPS:
        if name in section and name not in found:
            found.append(name)
    # 按文章里出现的顺序排
    found.sort(key=lambda n: section.find(n))
    if not found:
        return None
    is_full = ("全图" in section) or set(found) == ALL_MAPS
    return {"maps": found, "is_full": is_full}


def _fmt_end_datetime(y, mo, d, h, mi):
    return f"{int(mo)}月{int(d)}日{int(h)}:{int(mi):02d}"


def parse_events(sections):
    events = []
    # 集体复刻（排前面，和现有页面顺序一致）
    group = find_section(sections, "集体复刻")
    if group:
        tm = re.search(
            r"复刻时间[:：]\s*(\d{4})\.(\d{1,2})\.(\d{1,2})\s*(\d{1,2}):(\d{2})"
            r"\s*[-–—~]\s*(\d{4})\.(\d{1,2})\.(\d{1,2})\s*(\d{1,2}):(\d{2})",
            group,
        )
        scope_m = re.search(r"复刻范围[:：]\s*([^\n]+)", group)
        if tm:
            end_md = f"{int(tm.group(7))}月{int(tm.group(8))}日"
            season = None
            if scope_m:
                sm = re.search(r"(.+?季)", clean(scope_m.group(1)))
                season = sm.group(1) if sm else None
            label = f"{season}集体复刻" if season else "集体复刻"
            events.append(f"{label}，{end_md}结束")
    # 先祖复刻
    spirit = find_section(sections, "先祖复刻")
    if spirit:
        name_m = re.search(r"复刻先祖[:：]\s*([^\n]+)", spirit)
        tm = re.search(
            r"复刻时间[:：]\s*(\d{4})\.(\d{1,2})\.(\d{1,2})\s*(\d{1,2}):(\d{2})"
            r"\s*[-–—~]\s*(\d{4})\.(\d{1,2})\.(\d{1,2})\s*(\d{1,2}):(\d{2})",
            spirit,
        )
        if name_m and tm:
            name = clean(name_m.group(1))
            end = _fmt_end_datetime(tm.group(6), tm.group(7), tm.group(8), tm.group(9), tm.group(10))
            events.append(f"复刻先祖：{name}，{end}结束")
    return events


def parse_article_text(text, today):
    sections = split_sections(text)
    # 校验文章发布日期（有就校验，防止拿到旧文章）
    pub = re.search(r"发布时间[:：]\s*(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if pub:
        pub_date = (int(pub.group(1)), int(pub.group(2)), int(pub.group(3)))
        if pub_date != (today.year, today.month, today.day):
            log(f"文章发布日期 {pub_date} 不是今天，弃用")
            return None
    data = {
        "tasks": parse_tasks(find_section(sections, "每日任务")),
        "seasonal_map": parse_seasonal(find_section(sections, "季节蜡烛")),
        "seasonal_spots": None,  # 来源文章里详细位置只有图片，文本解析不到
        "big_candles": parse_big_candles(find_section(sections, "大蜡烛")),
        "shard": parse_shard(find_section(sections, "落石点")),
        "events": parse_events(sections),
    }
    return data


# 文章正文配图（九游上传的图片）的路径特征；头像、logo、相关文章图不在此列
CONTENT_IMG_MARKER = "ieu-gdc-mng"
CONTENT_IMG_PATH = "/files/"


def parse_seasonal_image_url(html):
    """从文章 HTML 里找季蜡小节的第一张配图（位置图）。找不到返回 None。"""
    soup = BeautifulSoup(html, "html.parser")
    current = None
    for node in soup.descendants:
        if isinstance(node, str):
            t = node.strip()
            if not t:
                continue
            if t in ("玩家评论", "相关阅读"):
                break
            m = HEADER_RE.search(t)
            if m:
                header = m.group(0)
                if "季节蜡烛" in header:
                    current = "seasonal"
                elif "大蜡烛" in header:
                    current = "big"
                elif "每日任务" in header:
                    current = "tasks"
                elif "落石" in header:
                    current = "shard"
                else:
                    current = None
        elif getattr(node, "name", None) == "img" and current == "seasonal":
            src = node.get("src") or ""
            if CONTENT_IMG_MARKER in src and CONTENT_IMG_PATH in src:
                return urljoin("https://www.9game.cn", src)
    return None


def _download_bytes(url, tries=2):
    last_err = None
    for i in range(tries):
        try:
            r = requests.get(url, headers=UA, timeout=25)
            r.raise_for_status()
            return r.content
        except Exception as e:
            last_err = e
            log(f"图片下载失败（第 {i + 1}/{tries} 次）：{url}：{e}")
            time.sleep(3 * (i + 1))
    log(f"图片下载失败：{url}：{last_err}")
    return None


def download_seasonal_image(img_url, out_dir):
    """把季蜡位置图下载到 out_dir/assets/，压成一张小图。
    成功返回页面里用的相对路径，失败返回 None（页面只写地图，不显示坏图）。
    没有新图时删掉旧图，避免页面显示昨天的图。"""
    assets_dir = os.path.join(out_dir, "assets")
    os.makedirs(assets_dir, exist_ok=True)
    jpg_path = os.path.join(assets_dir, "seasonal.jpg")
    png_path = os.path.join(assets_dir, "seasonal.png")
    for p in (jpg_path, png_path):
        if os.path.exists(p):
            os.remove(p)
    if not img_url:
        return None
    data = _download_bytes(img_url)
    if data is None:
        # 直连九游 CDN 失败时走图片代理再试一次（该 CDN 有时从境外连不上）
        proxy_url = "https://images.weserv.nl/?url=" + quote(img_url, safe="")
        log("直连图片失败，改走图片代理重试")
        data = _download_bytes(proxy_url)
    if data is None:
        return None
    if not (data[:8] == b"\x89PNG\r\n\x1a\n" or data[:2] == b"\xff\xd8"):
        log("下载到的不是图片，放弃")
        return None
    try:
        from PIL import Image
        import io
        im = Image.open(io.BytesIO(data)).convert("RGB")
        if im.width > 720:
            im = im.resize((720, int(im.height * 720 / im.width)), Image.LANCZOS)
        im.save(jpg_path, "JPEG", quality=82)
        log(f"季蜡位置图已保存：{jpg_path}（{os.path.getsize(jpg_path)} 字节）")
        return "assets/seasonal.jpg"
    except Exception as e:
        log(f"图片处理失败（{e}），改存原图")
        ext = ".png" if data[:8] == b"\x89PNG\r\n\x1a\n" else ".jpg"
        raw_path = png_path if ext == ".png" else jpg_path
        with open(raw_path, "wb") as f:
            f.write(data)
        return "assets/seasonal.png" if ext == ".png" else "assets/seasonal.jpg"


CSS = """  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif; background: #f2f7f4; color: #22302a; line-height: 1.7; padding: 20px 16px 32px; }
  .card { max-width: 560px; margin: 0 auto; background: #fff; border-radius: 16px; padding: 22px 20px; box-shadow: 0 2px 12px rgba(0,0,0,0.06); }
  h1 { font-size: 22px; text-align: center; margin-bottom: 4px; }
  .date { text-align: center; color: #7a8a82; font-size: 14px; margin-bottom: 18px; }
  h2 { font-size: 16px; margin: 18px 0 6px; padding-left: 10px; border-left: 4px solid #7fc8a9; }
  ul { padding-left: 22px; }
  li { margin: 4px 0; }
  .foot { text-align: center; color: #9aa8a1; font-size: 12px; margin-top: 20px; }
  .seasonal-img { width: 100%; border-radius: 10px; margin-top: 8px; display: block; }"""

NOTE_CSS = """
  .note { color: #7a8a82; font-size: 13px; margin-top: 4px; }"""

CSS_WITH_NOTE = CSS + NOTE_CSS


def _li(items):
    return "\n".join(f"    <li>{x}</li>" for x in items)


def render_html(data, date_str, source_url=None, seasonal_img=None):
    tasks = data.get("tasks")
    seasonal_map = data.get("seasonal_map")
    seasonal_spots = data.get("seasonal_spots")
    big = data.get("big_candles")
    shard = data.get("shard")
    events = data.get("events") or []

    # 每日任务
    if tasks:
        tasks_html = "  <ul>\n" + _li(tasks) + "\n  </ul>"
    else:
        tasks_html = "  <ul>\n    <li>待更新</li>\n  </ul>"

    # 季节蜡烛（有详细位置就逐条列，没有就只写地图）
    if seasonal_map:
        if seasonal_spots:
            seasonal_html = "  <ul>\n" + _li(
                [f"{seasonal_map}：{s}" for s in seasonal_spots]
            ) + "\n  </ul>"
        else:
            seasonal_html = f"  <ul>\n    <li>{seasonal_map}</li>\n  </ul>"
    else:
        seasonal_html = "  <ul>\n    <li>待更新</li>\n  </ul>"
    seasonal_note = ""
    if source_url:
        seasonal_note = (
            f'  <p class="note">季蜡详细位置图见'
            f'<a href="{source_url}" target="_blank" rel="noopener">九游今日攻略</a></p>'
        )
    seasonal_img_html = ""
    if seasonal_img:
        seasonal_img_html = (
            f'  <img class="seasonal-img" src="{seasonal_img}" alt="今日季节蜡烛位置">\n'
        )

    # 大蜡烛
    if big:
        if big.get("is_full"):
            big_html = "  <ul><li>全图大蜡烛</li></ul>"
        else:
            big_html = f"  <ul><li>{'、'.join(big['maps'])}</li></ul>"
    else:
        big_html = "  <ul>\n    <li>待更新</li>\n  </ul>"

    # 红石：没有就不写；解析失败写待更新
    shard_html = ""
    if isinstance(shard, dict):
        shard_html = (
            "\n  <h2>红石</h2>\n  <ul>\n"
            f"    <li>{shard['location']}</li>\n"
            f"    <li>{'、'.join(shard['times'])}</li>\n"
            "  </ul>\n"
        )
    elif shard == "UNKNOWN":
        shard_html = "\n  <h2>红石</h2>\n  <ul>\n    <li>待更新</li>\n  </ul>\n"

    # 活动
    if events:
        events_html = "  <ul>\n" + _li(events) + "\n  </ul>"
    else:
        events_html = "  <ul>\n    <li>待更新</li>\n  </ul>"

    css = CSS_WITH_NOTE if source_url else CSS
    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Sky 每日情报</title>
<style>
{css}
</style>
</head>
<body>
<div class="card">
  <h1>Sky 每日情报</h1>
  <p class="date">{date_str}</p>

  <h2>每日任务</h2>
{tasks_html}

  <h2>季节蜡烛</h2>
{seasonal_html}
{seasonal_img_html}{seasonal_note}
  <h2>大蜡烛</h2>
{big_html}
{shard_html}
  <h2>活动</h2>
{events_html}

  <p class="foot">每天早上更新一次</p>
</div>
</body>
</html>
"""
    return html


def fetch_today_data(today):
    m, d = today.month, today.day
    url, series = discover_article(m, d)
    if not url:
        log("新闻列表里没找到今天的攻略文章")
        return None, None, None
    log(f"找到今天的文章（{series}）：{url}")
    html = fetch(url)
    text = article_text(html)
    data = parse_article_text(text, today)
    if data is None:
        log("文章发布日期不是今天，弃用")
        return None, None, None
    return data, url, html


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="index.html")
    ap.add_argument("--date", default=None, help="YYYY-MM-DD（默认今天，北京时间）")
    ap.add_argument("--test-data", default=None, help="用 JSON 数据直接生成，不联网")
    ap.add_argument("--parse-file", default=None, help="只解析一篇已保存的文章文本并打印 JSON")
    ap.add_argument("--article-url", default=None, help="直接解析指定文章 URL")
    args = ap.parse_args()

    if args.date:
        today = datetime.strptime(args.date, "%Y-%m-%d").date()
    else:
        today = beijing_today()

    if args.parse_file:
        with open(args.parse_file, encoding="utf-8") as f:
            text = f.read()
        data = parse_article_text(text, today)
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    if args.test_data:
        with open(args.test_data, encoding="utf-8") as f:
            data = json.load(f)
        source_url = data.pop("source_url", None)
        seasonal_img = data.pop("seasonal_img", None)
        html = render_html(data, date_line(today), source_url, seasonal_img)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(html)
        log(f"已按测试数据生成 {args.out}")
        return 0

    data, url, html = None, None, None
    try:
        if args.article_url:
            html = fetch(args.article_url)
            text = article_text(html)
            data = parse_article_text(text, today)
            url = args.article_url
        else:
            data, url, html = fetch_today_data(today)
    except Exception as e:
        log(f"抓取过程出错：{e}")

    if data is None:
        log("没有拿到今天的情报，生成全待更新页")
        data = {
            "tasks": None,
            "seasonal_map": None,
            "seasonal_spots": None,
            "big_candles": None,
            "shard": "UNKNOWN",
            "events": [],
        }
        url = None
    seasonal_img = None
    if html and data is not None:
        out_dir = os.path.dirname(os.path.abspath(args.out))
        seasonal_img = download_seasonal_image(parse_seasonal_image_url(html), out_dir)
    html = render_html(data, date_line(today), url, seasonal_img)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(html)
    log(f"已生成 {args.out}（任务={data.get('tasks')}, 季蜡={data.get('seasonal_map')}, "
        f"大蜡={data.get('big_candles')}, 红石={data.get('shard')}, 活动={len(data.get('events') or [])} 条，"
        f"季蜡图={seasonal_img}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
