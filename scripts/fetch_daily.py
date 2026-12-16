#!/usr/bin/env python3
"""Sky 国服每日情报：抓取九游每日攻略 -> 生成 index.html。

数据来源：九游《光·遇》每日任务攻略（转载自“游离今天翻车了吗”，国服）。
  主源：GM 系列《光·遇》M.D每日任务攻略.（约北京时间 10:40-11:30 发布）
  备源：00:00 系列 光·遇【M.D每日任务】季蜡·大蜡·落石点·复刻信息（北京时间 00:00 发布）
发现方式：九游光遇新闻列表 https://www.9game.cn/skygy/news-9-1/（第 1 页找不到就翻第 2 页），
按标题里的当天日期匹配。两个系列内容一致，任选其一即可。
备选来源：荣耀社区光·遇板块（forumid-171），只在九游没有当天文章时用；
  板块页直接列出帖子标题+作者，找标题是《光·遇》M.D每日任务攻略的帖子
  （约北京时间 11:23 发布，内容和九游同一篇，也有季蜡位置图）。
第二备选：233乐园光·遇社区（circle 页），在九游没有文章时先试它、再试荣耀；
  社区页是服务端渲染的，直接列出帖子标题，找标题是《光·遇》M.D每日任务攻略
  的帖子（官方网易游戏小管家约 10:54 发布，也有用户转载帖，内容和九游同一篇）。
  注意：社区页列出的帖子有的已删（点进去 404），要逐个试、跳过死链；
  233 的每日帖 2026-11-27 之后有几天没更新（11.28–11.30 的帖子在社区页上
  能看到标题但点进去已删），所以它只是备选，不能当主源。

解析不到的字段一律写“待更新”，绝不编造。红石和黑石都显示（黑石用灰色卡片）；
当天无落石时不写落石一节。季节蜡烛的 4 个详细位置点在来源文章里只有图片，
文本解析不到，所以把那张位置图下载下来附在页面上（assets/seasonal.jpg，
下载失败时只写地图并附原文链接）。落石小节后也有一张位置图，同样下载下来
附在落石卡片里（assets/shard.jpg）；没有图或下载失败时卡片只显示文字。
国服落石还有一份提前排期（netease_shard_for_date）：文章没出或文章没给落石时
用排期补上；排期没有图，卡片只显示文字。00:00 系列文章没有配图，
图片只在 GM 系列（和荣耀帖子）有。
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
      直接解析指定文章（手动指定来源时用；荣耀、233乐园帖子 URL 也可以）。
  python fetch_daily.py --wechat-url https://mp.weixin.qq.com/s/xxxx
      微信公众号文章模式：只把文章配图按小节下载到 assets/（季蜡/任务/
      大蜡/落石各一张），并解析落石信息打印成 JSON；不生成 index.html
      （微信文章的任务和位置都在图片里，页面文字由 Muse 另外提供）。
      --article-url 传微信链接时也走这个模式。
"""

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta
from urllib.parse import quote, urljoin
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

NEWS_LIST_URLS = [
    "https://www.9game.cn/skygy/news-9-1/",
    "https://www.9game.cn/skygy/news-9-2/",
]
# 荣耀社区（备选来源，只在九游没有当天文章时用）。光·遇板块 forumid-171，
# 板块页是服务端渲染的，直接能列出帖子标题+作者+发布时间。
HONOR_PLATE_URL = "https://community-cn.honor.com/cngm/game/forumplate/forumId-171"
HONOR_BASE = "https://community-cn.honor.com"
HONOR_AUTHOR = "网易游戏小管家"  # 每日攻略的发布者（转载自游离今天翻车了吗）
# 233乐园（第二备选，只在九游没有当天文章时用）。光·遇社区 circle 页是
# 服务端渲染的，直接列出帖子标题；标题在 <h1> 里，帖子链接在标题前面最近的
# /post-detail/<id> 上。社区页列出的帖子有的已删（404），发现时返回全部候选，
# 调用方逐个试、跳过死链。
LEYUAN_CIRCLE_URL = "https://www.233leyuan.com/circle/1608780444353bb98e6f898da45a7b6b"
LEYUAN_BASE = "https://www.233leyuan.com"
LEYUAN_AUTHOR = "网易游戏小管家"  # 每日攻略的官方发布者；也有用户转载帖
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


def discover_honor_article(m, d):
    """从荣耀社区光·遇板块（forumid-171）找今天的攻略帖子。
    板块页是服务端渲染的，帖子标题+作者+发布时间都在 HTML 里。
    只认标题里日期是今天的《光·遇》M.D每日任务攻略，优先网易游戏小管家发的。
    找不到（还没发）返回 None。"""
    pat = re.compile(rf"《光·遇》{m}\.{d}每日任务攻略")
    try:
        html = fetch(HONOR_PLATE_URL)
    except RuntimeError as e:
        log(f"荣耀板块页抓取失败：{e}")
        return None
    soup = BeautifulSoup(html, "html.parser")
    fallback_url = None
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "topicdetail/topicid-" not in href:
            continue
        title = (a.get_text() or "").strip()
        if not title or not pat.search(title):
            continue
        url = urljoin(HONOR_BASE, href)
        if HONOR_AUTHOR in title:
            return url
        if fallback_url is None:
            fallback_url = url
    return fallback_url


def honor_article_text(html):
    """荣耀文章正文：只取 div.topic-content 里的文字，避免混进评论区和侧栏。
    找不到容器时退回通用提取。"""
    soup = BeautifulSoup(html, "html.parser")
    container = soup.find("div", class_="topic-content")
    if container is not None:
        text = container.get_text("\n")
        lines = [ln.strip() for ln in text.splitlines()]
        lines = [ln for ln in lines if ln]
        return "\n".join(lines)
    return article_text(html)


def honor_publish_date(html):
    """荣耀文章的发布时间（页面里第一个 YYYY-MM-DD HH:MM:SS），返回 (年, 月, 日)。
    找不到返回 None。"""
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})\s+\d{1,2}:\d{2}:\d{2}", html)
    if m:
        return (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return None


def _parse_honor_article(url, today):
    """抓一篇荣耀文章并解析。发布日期不是今天就弃用。
    返回 (data, html)，失败时 data 为 None。"""
    html = fetch(url)
    pub = honor_publish_date(html)
    if pub is not None and pub != (today.year, today.month, today.day):
        log(f"荣耀文章发布日期 {pub} 不是今天，弃用")
        return None, html
    if pub is None:
        log("荣耀文章里没找到发布时间，只按标题日期信任")
    text = honor_article_text(html)
    data = parse_article_text(text, today)
    return data, html


def discover_233_article(m, d):
    """从 233乐园光·遇社区页找今天的攻略帖子，返回候选 URL 列表（按页面顺序）。
    标题是《光·遇》M.D每日任务攻略的帖子都算候选（官方和用户转载都有）。
    社区页列出的帖子有的已删（点进去 404），调用方逐个试、跳过死链。
    找不到（还没发）返回空列表。"""
    pat = re.compile(rf"《光·遇》{m}\.{d}每日任务攻略")
    try:
        html = fetch(LEYUAN_CIRCLE_URL)
    except RuntimeError as e:
        log(f"233乐园社区页抓取失败：{e}")
        return []
    candidates = []
    for mobj in pat.finditer(html):
        # 标题在 <h1> 里，帖子链接在标题前面最近的 /post-detail/<id> 上
        window = html[max(0, mobj.start() - 3000):mobj.start()]
        hrefs = re.findall(r"/post-detail/(\d+)", window)
        if not hrefs:
            continue
        url = f"{LEYUAN_BASE}/post-detail/{hrefs[-1]}"
        if url not in candidates:
            candidates.append(url)
    return candidates


def leyuan_publish_date(html):
    """233乐园文章的发布时间（页面里的 ISO 时间，如 2026-11-27T10:54:36+08:00），
    返回 (年, 月, 日)。找不到返回 None。"""
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})T\d{1,2}:\d{2}:\d{2}\+08:00", html)
    if m:
        return (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return None


def _parse_233_article(url, today):
    """抓一篇 233乐园文章并解析。404（已删）或发布日期不是今天就弃用。
    死链很常见，所以只试一次、不重试，免得拖慢整个流程。
    返回 (data, html)，失败时 data 为 None。"""
    try:
        html = fetch(url, tries=1)
    except RuntimeError as e:
        log(f"233乐园文章抓取失败（可能已删）：{e}")
        return None, None
    pub = leyuan_publish_date(html)
    if pub is not None and pub != (today.year, today.month, today.day):
        log(f"233乐园文章发布日期 {pub} 不是今天，弃用")
        return None, html
    if pub is None:
        log("233乐园文章里没找到发布时间，只按标题日期信任")
    text = article_text(html)
    data = parse_article_text(text, today)
    return data, html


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
    """按『…』/【…】小标题把正文切成 {标题: 内容}。
    同一标题出现两次时合并内容（2026-12-14 文章『日程提醒』连写两次，
    第一个后面是空的、家具在第二个后面；只留第一个会把家具解析成空）。"""
    headers = [(m.start(), m.end(), m.group(0)) for m in HEADER_RE.finditer(text)]
    sections = {}
    for i, (s, e, h) in enumerate(headers):
        end = headers[i + 1][0] if i + 1 < len(headers) else len(text)
        body = text[e:end].strip()
        if h in sections and sections[h] and body and body not in sections[h]:
            sections[h] = sections[h] + "\n" + body
        elif h not in sections or not sections[h]:
            sections[h] = body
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
    """返回：None=今天无落石；dict=红石或黑石；"UNKNOWN"=解析失败。"""
    if section is None:
        return "UNKNOWN"
    if "今日无落石" in section:
        return None
    loc_m = re.search(r"位置[:：]\s*([^，,。\n]{1,20})", section)
    kind_m = re.search(r"性质[:：]\s*(红石|黑石)", section)
    times = re.findall(r"(\d{1,2}:\d{2})\s*[-~–—]\s*(\d{1,2}:\d{2})", section)
    if kind_m and kind_m.group(1) in ("红石", "黑石") and loc_m and times:
        location = clean(loc_m.group(1))
        time_list = [f"{a}–{b}" for a, b in times]
        return {"location": location, "kind": kind_m.group(1), "times": time_list}
    return "UNKNOWN"


# ---- 国服落石提前排期（不用等每天的文章）----
# 规则（Fandom NetEase / TapTap 国服规律，已用 2026-11-20、11-27、11-29、
# 11-30 四天的九游/荣耀国服每日文章逐字段核对：类型和时间全部一致）：
#   上半月（1-15 日）：黑石在周二；红石在周六、周日；周一、三、四、五无落石。
#   下半月（16-31 日）：黑石在周三；红石在周五、周日；周一、二、四、六无落石。
#   每天三波，时间均为北京时间。
# 地图轮换：暮土 -> 禁阁 -> 雨林 -> 霞谷 -> 云野，每月从头开始，
#   每月第一个落石日是暮土，之后每过一个落石日进一位（不按日历天数）。
# 注意：tholeskygl 的 12 月排期图（Instagram/Facebook）是国际服的，
#   和国服规则大面积对不上，绝不能用。
# 具体落点只知道 2026-12-01 一个（暮土破碎神庙），其余日期只写地图名，
# 等每天的文章确认具体落点。
NETEASE_REALM_CYCLE = ["暮土", "禁阁", "雨林", "霞谷", "云野"]
# weekday()：周一=0 … 周日=6。值是 (kind, [(开始, 结束), ...])。
_NETEASE_FIRST_HALF = {  # 1-15 日
    1: ("黑石", [("09:08", "10:00"), ("14:08", "15:00"), ("19:08", "20:00")]),  # 周二
    # 红石 4 窗口：12 月 5 日（周六）文章核实为 10:08、14:08、19:08、22:08，
    # 与十二月碎石日历（@光遇Beta搬运工）一致；周日、周五的第四窗口同按日历。
    5: ("红石", [("10:08", "11:00"), ("14:08", "15:00"), ("19:08", "20:00"), ("22:08", "23:00")]),  # 周六
    6: ("红石", [("07:08", "08:00"), ("13:08", "14:00"), ("19:08", "20:00"), ("21:08", "22:00")]),  # 周日
}
_NETEASE_SECOND_HALF = {  # 16-31 日
    2: ("黑石", [("09:08", "10:00"), ("15:08", "16:00"), ("21:08", "22:00")]),  # 周三
    4: ("红石", [("11:08", "12:00"), ("17:08", "18:00"), ("21:08", "22:00"), ("23:08", "24:00")]),  # 周五
    6: ("红石", [("07:08", "08:00"), ("13:08", "14:00"), ("19:08", "20:00"), ("21:08", "22:00")]),  # 周日
}


# 2026 年 12 月已公布落石日历（微博 @光遇Beta搬运工，经微信文章核对）：
# 类型/星期与上面的排期规则一致，但地图与轮换推算不符，以日历的精确地点为准。
# 红石第四窗口已由 12 月 5 日（周六）文章核实（10:08、14:08、19:08、22:08），
# 周日、周五的第四窗口（21:08）同按日历，已接进上面三张表。
_NETEASE_DEC_2026 = {
    (2026, 12, 1): "暮土边陲荒漠",
    (2026, 12, 5): "霞谷圆梦村",
    (2026, 12, 6): "暮土失落方舟",
    (2026, 12, 8): "云野蝴蝶平原",
    (2026, 12, 12): "禁阁水母湾",
    (2026, 12, 13): "云野圣岛",
    (2026, 12, 15): "霞谷滑冰场",
    (2026, 12, 16): "暮土远古战场",
    (2026, 12, 18): "云野云顶浮石",
    (2026, 12, 20): "霞谷雪隐峰",
    (2026, 12, 23): "云野仙乡",
    (2026, 12, 25): "霞谷圆梦村",
    (2026, 12, 27): "禁阁水母湾",
    (2026, 12, 30): "霞谷滑冰场",
}


def netease_shard_for_date(d):
    """国服提前落石排期。d 是 datetime.date。
    返回 None=当天无落石；dict=落石，格式和 parse_shard 一致
    （{"location": ..., "kind": "红石"|"黑石", "times": ["07:08–08:00", ...]}，
    时间里的连接符是 en dash，和 parse_shard 的格式一致）。
    地图只写中文名；2026 年 12 月用已公布日历的精确地点，其他月份用轮换推算。"""
    table = _NETEASE_FIRST_HALF if d.day <= 15 else _NETEASE_SECOND_HALF
    entry = table.get(d.weekday())
    if entry is None:
        return None
    kind, windows = entry
    # 2026 年 12 月有已公布日历，以日历的精确地点为准
    key = (d.year, d.month, d.day)
    if key in _NETEASE_DEC_2026:
        location = _NETEASE_DEC_2026[key]
    else:
        # 数本月到今天为止的落石日，定地图（每月第一个落石日是暮土）
        count = 0
        cur = d.replace(day=1)
        while cur <= d:
            t = _NETEASE_FIRST_HALF if cur.day <= 15 else _NETEASE_SECOND_HALF
            if cur.weekday() in t:
                count += 1
            cur += timedelta(days=1)
        realm = NETEASE_REALM_CYCLE[(count - 1) % len(NETEASE_REALM_CYCLE)]
        location = realm
    return {
        "location": location,
        "kind": kind,
        "times": [f"{a}–{b}" for a, b in windows],
    }


def parse_tasks(section):
    """解析每日任务。返回 (tasks, notes)：tasks 是 4 条任务名（字符串列表），
    notes 是 {任务名: 说明}——任务名后面常跟着一句位置/做法（如
    「在沉船冥想」暮土沉船，沉船内中间一层），一并抓出来，页面上直接写清楚，
    没图也能看懂。抓不到说明时该任务不在 notes 里，页面改用 task_description()。
    任务名在「」里；00:00 系列会把任务名拆成多行（「 / 名字 / 」各占一行），
    所以用 DOTALL 在整个小节里找，不按行处理。任务名里不含空格，顺手去掉换行。"""
    if section is None:
        return None, {}
    tasks = []
    notes = {}
    matches = list(re.finditer(r"「([^」]{2,60})」", section, re.DOTALL))
    for i, m in enumerate(matches):
        name = re.sub(r"\s+", "", m.group(1))
        name = clean(name)
        if not name or name in tasks:
            continue
        tasks.append(name)
        # 说明 = 这个「」之后、下一个「 或下一节标题之前的那段文字
        end = matches[i + 1].start() if i + 1 < len(matches) else len(section)
        raw = section[m.end():end]
        # 去掉开头和结尾的编号（如开头的 "1、"、结尾的 "\n2、"——那是下一个任务的序号），
        # 再去掉换行/多余空格，截到下一节标题（『...』）为止
        raw = re.sub(r"^\s*\d+[、．.]\s*", "", raw)
        raw = re.sub(r"\s*\d+[、．.]\s*$", "", raw)
        raw = clean(raw).split("『")[0].strip()
        # 只保留像样的一句说明：太短/太长/带「」的都不要，避免把无关文字带进来
        if raw and 2 <= len(raw) <= 60 and "「" not in raw:
            notes[name] = raw
        if len(tasks) >= 4:
            break
    if len(tasks) < 4:
        log(f"每日任务只解析到 {len(tasks)} 条（需要 4 条）：{tasks}")
        return None, {}
    return tasks[:4], notes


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
        # 文章只写「全图」、不逐个列地图时（2026-12-14），全图就是五张图都有
        if "全图" in section:
            return {"maps": list(MAPS), "is_full": True}
        return None
    is_full = ("全图" in section) or set(found) == ALL_MAPS
    return {"maps": found, "is_full": is_full}


def _fmt_end_datetime(y, mo, d, h, mi):
    return f"{int(mo)}月{int(d)}日{int(h)}:{int(mi):02d}"


def parse_furniture(section):
    """解析筑巢工坊本周家具。返回 None 或
    {"week": "第7/13周", "items": [...], "refresh_in": "5天23小时59分"}。
    家具每周刷新、13 周一轮；文章的『日程提醒』小节里有。微信文章没有这一节，
    走微信时由 Muse 另外从九游补。"""
    if section is None:
        return None
    # 去掉换行/多余空格，避免 HTML 断行把家具名切开
    flat = re.sub(r"\s+", "", section)
    m = re.search(r"本周家具（每13周为一轮，这是第(\d+)/13周）[:：]([^『。]+)", flat)
    if not m:
        return None
    items = [it.strip() for it in m.group(2).split("、") if it.strip()]
    if not items:
        return None
    r = re.search(r"距离下次刷新还([^。]+)", flat)
    return {
        "week": f"第{m.group(1)}/13周",
        "items": items,
        "refresh_in": r.group(1) if r else "",
    }


# 家具中文名 → 仓库里 assets/furniture/ 的图标文件名。
# 图标来自 Sky wiki 筑巢工坊轮换表（prop-icon），家具本身国服国际服一样。
# 只有文件已传到仓库的那周才显示图标；没传的周自动只显示文字，不报错。
# 每周家具换了，先把那周的图标传到 assets/furniture/，再跑自动更新。
FURNITURE_ICONS = {
    # 第 7 周（2026-12-01 起，图标已传）
    "宽单人沙发": "sofa-side.png",
    "长形茶台": "long-table.png",
    "浴桶": "small-bathtub.png",
    "方框中地毯": "solid-rug.png",
    # 第 8 周（2026-12-07 起，图标已传）
    "正方床头柜": "kitchen-drawers.png",
    "长方茶台": "coffee-table.png",
    "堆叠蜡烛灯": "candle-light.png",
    "条纹中地毯": "medium-stripes-rug.png",
    # 第 9 周（2026-12-14 起，图标已传；中文名按 2026-12-14 九游/233/荣耀文章）
    "厨具套装壁挂": "wall-pot-rack.png",
    "带盖方盒": "closed-box.png",
    "洗漱台": "washstand.png",
    "格纹中地毯": "medium-diamonds-rug.png",
    # 第 2 周
    "小靠背板凳": "chair.png",
    "置物架": "tall-shelf.png",
    "致梵高椅子": "arles-bedroom-chair.png",
    "致梵高杂物桌": "arles-bedroom-table.png",
    # 第 3 周
    "双人沙发": "bench.png",
    "带抽屉长桌": "desk.png",
    "拼色靠垫": "pillow-two-colors.png",
    "致梵高收纳箱": "arles-crate.png",
    "致梵高床": "arles-bedroom-bed.png",
    # 第 4 周
    "扁长桌柜": "console-table.png",
    "折叠毛巾": "folded-cloth.png",
    "条纹小地毯": "stripes-rug.png",
    "致梵高写信台": "arles-console-table.png",
    "致梵高画具收纳盒": "arles-painting-set.png",
    "单人沙发": "armchair.png",
    # 第 5 周
    "3人沙发": "loveseat.png",
    "方形矮桌": "round-dining-table.png",
    "绿植": "plant-stand.png",
    "箭头纹小地毯": "classic-rug.png",
    "致梵高摇椅": "arles-rocking-chair.png",
    "致梵高书桌": "arles-desk.png",
    # 第 6 周
    "转角沙发": "sofa-corner.png",
    "方形茶台": "square-dining-table.png",
    "三角壁灯": "wall-sconce.png",
    "致梵高玻璃罩灯": "arles-oil-lamp.png",
    "半圆小地毯": "half-circle-rug.png",
}


def attach_furniture_icons(furniture, out_dir):
    """把家具 items 里的文字条目换成带图标的 dict（有图标文件时才换）。
    furniture 是 parse_furniture 的返回值；out_dir 是 index.html 所在目录，
    用来确认 assets/furniture/<图标> 是否已在仓库里。没图标的条目保持文字。"""
    if not furniture or not furniture.get("items"):
        return furniture
    furn_dir = os.path.join(out_dir, "assets", "furniture")
    new_items = []
    for it in furniture["items"]:
        if isinstance(it, dict):
            new_items.append(it)
            continue
        name = re.sub(r"（[^）]*）$", "", it).strip()
        fname = FURNITURE_ICONS.get(name)
        if fname and os.path.exists(os.path.join(furn_dir, fname)):
            new_items.append({"name": it, "img": f"assets/furniture/{fname}"})
        else:
            new_items.append(it)
    furniture["items"] = new_items
    return furniture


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
    tasks, task_notes = parse_tasks(find_section(sections, "每日任务"))
    data = {
        "tasks": tasks,
        "task_notes": task_notes,
        "seasonal_map": parse_seasonal(find_section(sections, "季节蜡烛")),
        "seasonal_spots": None,  # 来源文章里详细位置只有图片，文本解析不到
        "big_candles": parse_big_candles(find_section(sections, "大蜡烛")),
        "shard": parse_shard(find_section(sections, "落石点")),
        "events": parse_events(sections),
        "furniture": parse_furniture(find_section(sections, "日程提醒")),
    }
    return data


# 文章正文配图（上传的图片）的路径特征；头像、logo、相关文章图不在此列
CONTENT_IMG_MARKER = "ieu-gdc-mng"  # 九游 CDN
CONTENT_IMG_PATH = "/files/"        # 九游 CDN
HONOR_IMG_MARKER = "hihonor.com"    # 荣耀 CDN
HONOR_IMG_PATH = "/images/"         # 荣耀 CDN


def _is_content_img(src):
    """判断一张 <img> 是不是文章正文配图（不是头像/logo/装饰图）。
    九游和荣耀两家 CDN 都认；data: 内嵌图和 svg 一律不要。"""
    if not src or not src.startswith("http"):
        return False
    low = src.lower()
    if "avatar" in low or "logo" in low or low.endswith(".svg"):
        return False
    if CONTENT_IMG_MARKER in src and CONTENT_IMG_PATH in src:
        return True
    if HONOR_IMG_MARKER in src and HONOR_IMG_PATH in src:
        return True
    return False


def parse_section_image_url(html, target):
    """从文章 HTML 里找指定小节的第一张配图（位置图）。
    target：\"seasonal\"=季蜡小节，\"shard\"=落石小节。找不到返回 None。"""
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
        elif getattr(node, "name", None) == "img" and current == target:
            src = node.get("src") or ""
            if _is_content_img(src):
                return urljoin("https://www.9game.cn", src) if src.startswith("/") else src
    return None


# 落石位置参考图（文章没出、文章里没有落石配图时用）。
# 只是落点实拍：这个地点在国服和国际服是同一个地方、长得一样，
# 不是国际服排期数据；排期（哪天、红还是黑、几点）仍按国服规则算。
# 图片来自 Sky wiki（Fandom），直接引用原链接，不下载。
# 文章出了以后以文章自己的配图为准，这个只做备用。
SHARD_REF_IMAGES = {
    "暮土破碎神庙": "https://static.wikia.nocookie.net/sky-children-of-the-light/images/c/c7/Broken_Temple_%28Left%29_Black_Shard.jpg/revision/latest?cb=20260424102934",
}


def parse_seasonal_image_url(html):
    """从文章 HTML 里找季蜡小节的第一张配图（位置图）。找不到返回 None。"""
    return parse_section_image_url(html, "seasonal")


def parse_shard_image_url(html):
    """从文章 HTML 里找落石小节的第一张配图（位置图）。找不到返回 None。
    00:00 系列文章没有配图，返回 None 是正常的；提前排期（没文章时）没有
    文章图，改用 SHARD_REF_IMAGES 里的落点参考图（如果该地点有）。"""
    return parse_section_image_url(html, "shard")


def parse_big_image_url(html):
    """从文章 HTML 里找大蜡烛小节的第一张配图（位置图）。找不到返回 None。
    九游 GM 文章的大蜡小节一般有 5 张图，第一张是四格拼图（当天所有大蜡堆
    都在上面），取第一张就够了。00:00 系列文章没有配图，返回 None 是正常的。"""
    return parse_section_image_url(html, "big")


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


def download_article_image(img_url, out_dir, name, label):
    """把文章里的一张位置图下载到 out_dir/assets/，压成一张小图。
    name：文件名（不含扩展名），如 \"seasonal\" / \"shard\"；
    label：日志里用的名字，如 \"季蜡位置图\" / \"落石位置图\"。
    成功返回页面里用的相对路径，失败返回 None（页面只写文字，不显示坏图）。
    注意（2026-12-05 Reed 定）：永远不删旧图——只有新图成功下载下来才替换；
    没新图（文章没配图、下载失败）时留着原来的图，不删。之前先删后下的做法
    会在后面某次跑到没图的文章时把图全删光，今天 12:59 那次就是这么丢的。"""
    assets_dir = os.path.join(out_dir, "assets")
    os.makedirs(assets_dir, exist_ok=True)
    jpg_path = os.path.join(assets_dir, f"{name}.jpg")
    png_path = os.path.join(assets_dir, f"{name}.png")
    if not img_url:
        # 没新图：留着原来的，不删。返回现有图的路径（有的话），没有返回 None。
        if os.path.exists(jpg_path):
            return f"assets/{name}.jpg"
        if os.path.exists(png_path):
            return f"assets/{name}.png"
        return None
    data = _download_bytes(img_url)
    if data is None:
        # 直连九游 CDN 失败时走图片代理再试一次（该 CDN 有时从境外连不上）。
        # weserv 不接受带协议头的链接，先去掉 https:// 再编码。
        no_scheme = re.sub(r"^https?://", "", img_url)
        proxy_url = "https://images.weserv.nl/?url=" + quote(no_scheme, safe="")
        log("直连图片失败，改走图片代理重试")
        data = _download_bytes(proxy_url)
    if data is None:
        # 下载失败：留着原来的图，不删。
        log(f"{label}下载失败，保留原图")
        if os.path.exists(jpg_path):
            return f"assets/{name}.jpg"
        if os.path.exists(png_path):
            return f"assets/{name}.png"
        return None
    if not (data[:8] == b"\x89PNG\r\n\x1a\n" or data[:2] == b"\xff\xd8"
            or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")):
        log("下载到的不是图片，放弃")
        if os.path.exists(jpg_path):
            return f"assets/{name}.jpg"
        if os.path.exists(png_path):
            return f"assets/{name}.png"
        return None
    # 新图拿到了，才删旧图、写新图。
    for p in (jpg_path, png_path):
        if os.path.exists(p):
            os.remove(p)
    try:
        from PIL import Image
        import io
        im = Image.open(io.BytesIO(data)).convert("RGB")
        if im.width > 720:
            im = im.resize((720, int(im.height * 720 / im.width)), Image.LANCZOS)
        im.save(jpg_path, "JPEG", quality=82)
        log(f"{label}已保存：{jpg_path}（{os.path.getsize(jpg_path)} 字节）")
        return f"assets/{name}.jpg"
    except Exception as e:
        log(f"图片处理失败（{e}），改存原图")
        ext = ".png" if data[:8] == b"\x89PNG\r\n\x1a\n" else ".jpg"
        raw_path = png_path if ext == ".png" else jpg_path
        with open(raw_path, "wb") as f:
            f.write(data)
        return f"assets/{name}.png" if ext == ".png" else f"assets/{name}.jpg"


def download_seasonal_image(img_url, out_dir):
    """把季蜡位置图下载到 out_dir/assets/，压成一张小图。
    成功返回页面里用的相对路径，失败返回 None（页面只写地图，不显示坏图）。
    没有新图时删掉旧图，避免页面显示昨天的图。"""
    return download_article_image(img_url, out_dir, "seasonal", "季蜡位置图")


def download_shard_image(img_url, out_dir):
    """把落石位置图下载到 out_dir/assets/shard.jpg，压成一张小图。
    成功返回页面里用的相对路径，失败返回 None（卡片只显示文字）。
    没有新图时删掉旧图，避免页面显示昨天的图。"""
    return download_article_image(img_url, out_dir, "shard", "落石位置图")


def download_big_image(img_url, out_dir):
    """把大蜡烛位置图下载到 out_dir/assets/bigcandles.jpg，压成一张小图。
    成功返回页面里用的相对路径，失败返回 None（卡片只显示文字）。
    没有新图时删掉旧图，避免页面显示昨天的图。"""
    return download_article_image(img_url, out_dir, "bigcandles", "大蜡烛位置图")


# ---- 微信公众号文章（手动备用源）----
# 微信的文章发现不了（搜狗被拦、profile_ext 要登录会话、搜索引擎不收录），
# 所以只能由用户发链接。拿到链接后，这里负责：抓文章、按小节把配图下载到
# assets/（季蜡/任务/大蜡/落石各一张），并从文字里解析落石信息。
# 文章文字只有大纲+落石信息，任务名/季蜡位置/大蜡位置都在图片里，
# 脚本读不了图片，所以不生成 index.html——页面文字由 Muse 另外提供。
WECHAT_UA = {
    "User-Agent": (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 "
        "MicroMessenger/8.0.40"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
# 微信文章小节标题里的关键词 -> 页面里的图名（assets/<name>.jpg）。
# 小节标题形如“1、季蜡位置”“2、任务位置”“3、大蜡烛”“4、黑石：”。
WECHAT_SECTION_KEYWORDS = [
    ("季蜡", "seasonal"),
    ("任务", "tasks"),
    ("大蜡烛", "big"),
    ("黑石", "shard"),
    ("红石", "shard"),
    ("落石", "shard"),
]
WECHAT_NUMBERED_HEADER_RE = re.compile(r"^\d+、\s*(.+)$")
# 正文里出现这个就不是正文小节了（后面是碎石日历等附录），不要把附录图算进落石。
WECHAT_APPENDIX_MARKERS = ("碎石参考", "参考日历")


def _wechat_section_of(header_text):
    """一段小节标题属于哪个图。返回图名（seasonal/tasks/big/shard），
    不是小节标题时返回 None；是附录标题时返回 'appendix'。"""
    t = (header_text or "").strip()
    if not t:
        return None
    for marker in WECHAT_APPENDIX_MARKERS:
        if marker in t:
            return "appendix"
    for keyword, name in WECHAT_SECTION_KEYWORDS:
        if keyword in t:
            return name
    return None


def fetch_wechat_article(url, tries=3):
    """抓一篇微信公众号文章（mp.weixin.qq.com），用微信手机 UA。
    遇到验证码页（环境异常/去验证）或抓取失败返回 (None, 错误信息)，
    绝不抛异常、不编造。成功返回 (正文文本, 完整 HTML)。"""
    last_err = None
    for i in range(tries):
        try:
            r = requests.get(url, headers=WECHAT_UA, timeout=25, allow_redirects=True)
            r.raise_for_status()
            html = r.text
            if "环境异常" in html or "去验证" in html:
                last_err = "微信验证码拦截"
                log(f"微信文章抓取失败（第 {i + 1}/{tries} 次）：{url}：{last_err}")
                time.sleep(5 * (i + 1))
                continue
            if "js_content" not in html:
                last_err = "页面里没有文章正文（js_content）"
                log(f"微信文章抓取失败（第 {i + 1}/{tries} 次）：{url}：{last_err}")
                time.sleep(5 * (i + 1))
                continue
            soup = BeautifulSoup(html, "html.parser")
            content = soup.find("div", id="js_content")
            text = content.get_text("\n") if content is not None else soup.get_text("\n")
            lines = [ln.strip() for ln in text.splitlines()]
            lines = [ln for ln in lines if ln]
            return "\n".join(lines), html
        except Exception as e:
            last_err = e
            log(f"微信文章抓取失败（第 {i + 1}/{tries} 次）：{url}：{e}")
            time.sleep(5 * (i + 1))
    return None, f"抓取失败：{url}：{last_err}"


def parse_wechat_article(html):
    """从微信文章 HTML 里按小节找配图（只看正文 div#js_content，按文档顺序走）。
    返回 {"images": {"seasonal": url|None, "tasks": ..., "big": ..., "shard": ...},
           "shard_kind": "黑石"|"红石"|None,
           "shard_text": "黑石/红石小节的文字"}。
    每个小节只取标题后第一张图；标题前面的封面图不要；附录（碎石日历）的图不要。
    图片只认 mmbiz.qpic.cn（微信 CDN），data-src 优先于 src。"""
    soup = BeautifulSoup(html, "html.parser")
    content = soup.find("div", id="js_content")
    if content is None:
        content = soup
    images = {"seasonal": None, "tasks": None, "big": None, "shard": None}
    shard_kind = None
    shard_lines = []
    current = None
    for node in content.descendants:
        if isinstance(node, str):
            t = node.strip()
            if not t:
                continue
            section = None
            m = WECHAT_NUMBERED_HEADER_RE.match(t)
            if m:
                # 带编号的小节标题，如“1、季蜡位置”“4、黑石：”
                section = _wechat_section_of(m.group(1))
                if section is None:
                    # 编号标题但没认出小节：重置，避免把附录图算进上一节
                    current = None
                    continue
            elif len(t) <= 10:
                # 短的独立标题，如“季蜡位置”；只认开头就是关键词的，
                # 避免“今日无落石”这类正文被误认成小节
                # 标题可能被拆成“1”和“、季蜡位置”两个节点，先去掉开头的顿号再认
                t2 = t.lstrip("、，,：: ")
                for keyword, name in WECHAT_SECTION_KEYWORDS:
                    if t2.startswith(keyword):
                        section = name
                        break
                if section is None and any(mk in t for mk in WECHAT_APPENDIX_MARKERS):
                    section = "appendix"
            elif any(mk in t for mk in WECHAT_APPENDIX_MARKERS):
                section = "appendix"
            if section == "appendix":
                current = "appendix"
                continue
            if section:
                current = section
                if section == "shard":
                    if "黑石" in t:
                        shard_kind = "黑石"
                    elif "红石" in t:
                        shard_kind = "红石"
                continue
            if current == "shard":
                shard_lines.append(t)
        elif getattr(node, "name", None) == "img":
            if current in images and images[current] is None:
                src = node.get("data-src") or node.get("src") or ""
                if "mmbiz.qpic.cn" in src:
                    images[current] = src
    return {
        "images": images,
        "shard_kind": shard_kind,
        "shard_text": "\n".join(shard_lines),
    }


def parse_wechat_shard(shard_text, shard_kind):
    """从微信文章黑石/红石小节的文字里解析落石。
    文字如：①位置:暮土图一 / ②降落时间:9:08-10:00、14:08-15:00、19:08-20:00。
    返回 dict（和 parse_shard 格式一致，时间用 en dash）或 None。
    注意：位置按文章原文（“暮土图一”），板子上用的“暮土边陲荒漠”
    是同一片地方的不同叫法，这里不擅自改名。"""
    if not shard_text or not shard_kind:
        return None
    loc_m = re.search(r"位置[:：]\s*([^，,。\n]{1,20})", shard_text)
    times = re.findall(r"(\d{1,2}:\d{2})\s*[-~–—]\s*(\d{1,2}:\d{2})", shard_text)
    if not loc_m or not times:
        return None
    return {
        "location": clean(loc_m.group(1)),
        "kind": shard_kind,
        "times": [f"{a}–{b}" for a, b in times],
    }


def download_wechat_images(section_images, out_dir):
    """把微信文章按小节找出来的配图下载到 out_dir/assets/。
    seasonal/tasks/big：有图就下载，没图就删旧图（不留昨天的图）；
    shard：只有有图时才下载，没图时不动现有的 assets/shard.jpg
    （落石位置图可能来自排期参考图，别删）。
    返回 {图名: 页面里用的相对路径或 None}。"""
    result = {}
    # 图名 -> assets 文件名（页面模板里引用的是 bigcandles.jpg，不是 big.jpg）
    labels = {"seasonal": "季蜡位置图", "tasks": "任务位置图", "big": "大蜡烛位置图"}
    asset_names = {"seasonal": "seasonal", "tasks": "tasks", "big": "bigcandles"}
    for name in ("seasonal", "tasks", "big"):
        result[name] = download_article_image(
            section_images.get(name), out_dir, asset_names[name], labels[name]
        )
    shard_url = section_images.get("shard")
    if shard_url:
        result["shard"] = download_article_image(shard_url, out_dir, "shard", "落石位置图")
    else:
        result["shard"] = None
    return result


def run_wechat_mode(url, out, today):
    """微信文章模式：抓文章、按小节下载配图到 assets/、解析落石，
    把结果 JSON 打印到 stdout。不生成 index.html（文章文字只有大纲，
    任务和位置都在图片里，页面文字由 Muse 另外提供）。
    返回 0=成功，1=失败。"""
    out_dir = os.path.dirname(os.path.abspath(out))
    if "mp.weixin.qq.com" not in url:
        print(json.dumps(
            {"ok": False, "error": "不是微信公众号文章链接", "url": url},
            ensure_ascii=False, indent=2,
        ))
        return 1
    text, html = fetch_wechat_article(url)
    if html is None:
        print(json.dumps(
            {"ok": False, "error": text, "url": url},
            ensure_ascii=False, indent=2,
        ))
        return 1
    # 文章标题里有日期（如“2026.12.1 光遇每日任务”），有就用它，没有就用今天
    article_date = today.isoformat()
    dm = re.search(r"(\d{4})\.(\d{1,2})\.(\d{1,2})", text or "")
    if dm:
        try:
            article_date = datetime(
                int(dm.group(1)), int(dm.group(2)), int(dm.group(3))
            ).date().isoformat()
        except ValueError:
            pass
    parsed = parse_wechat_article(html)
    shard = parse_wechat_shard(parsed["shard_text"], parsed["shard_kind"])
    saved = download_wechat_images(parsed["images"], out_dir)
    summary = {
        "ok": True,
        "url": url,
        "date": article_date,
        "shard": shard,
        "images": saved,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


# 当前季节；换季时改这里（同时检查下面的 EXTRA_EVENTS）。
SEASON = "珍珠季"

# 手动补充的活动（文章里没有的）。换季或活动结束时更新这里。
# 每个条目：title 标题；start/end 为 "YYYY-MM-DD" 或 None（None 表示不限制）；
# note_upcoming 开始前的描述；note_ongoing 进行中的描述。
# 渲染顺序：常驻条目（无起止日期，如当前季节）在最前，文章里的活动在中间，
# 有起止日期的条目在最后；end 过了的条目自动隐藏。
EXTRA_EVENTS = [
    {"title": SEASON, "start": None, "end": None,
     "note_upcoming": "",
     "note_ongoing": "当前季节进行中，季节蜡烛按上方位置每日刷新。"},
    {"title": "时装节", "start": "2026-12-03", "end": "2026-12-16",
     "note_upcoming": "12月3日 – 12月16日 · 还没开始，先攒蜡烛。",
     "note_ongoing": "12月3日 – 12月16日 · 进行中。"},
]

# 内联 SVG 图标（不用 emoji，不用外部图片）。
ICON_TASKS = """<svg viewBox="0 0 24 24" fill="none" stroke="#1f6feb" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="4"/><path d="M8.5 12.5l2.5 2.5 4.5-5"/></svg>"""
ICON_SEASONAL = """<svg viewBox="0 0 24 24" fill="none" stroke="#d97706" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2.5c1.8 2.6 3.5 4.4 3.5 7a3.5 3.5 0 1 1-7 0c0-2.6 1.7-4.4 3.5-7z"/><path d="M9.5 21h5"/></svg>"""
ICON_BIG = """<svg viewBox="0 0 24 24" fill="none" stroke="#d97706" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>"""
ICON_EVENTS = """<svg viewBox="0 0 24 24" fill="none" stroke="#1f6feb" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="16" rx="3"/><path d="M3 10h18M8 3v4M16 3v4"/></svg>"""
ICON_SHARD = """<svg viewBox="0 0 24 24" fill="none" stroke="#c0392b" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2.5L18 8.5 12 21.5 6 8.5z"/><path d="M6 8.5h12"/></svg>"""
ICON_SHARD_BLACK = """<svg viewBox="0 0 24 24" fill="none" stroke="#546e7a" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2.5L18 8.5 12 21.5 6 8.5z"/><path d="M6 8.5h12"/></svg>"""


def task_description(task):
    """给一条每日任务配一句说明。只做安全的模式匹配，绝不编造细节。"""
    m = re.search(r"在(.+?)和先祖玩耍（(.+?)）", task)
    if m:
        return f"{m.group(2)}，位置在{m.group(1)}。"
    if "做个动作" in task or "做动作" in task:
        return "对一位朋友使用任意动作即可完成。"
    m = re.search(r"收集(\d+)点(烛火|烛光)", task)
    if m:
        return f"任意地图收集烛火，累计满 {m.group(1)} 点即可。"
    if "击掌" in task:
        return "和一位朋友完成击掌互动即可。"
    return ""


# 任务说明说清楚 + 位置配图（2026-12-14 Reed 要求）：文章说明太简略时，
# 按已核实的位置展开成能照着走的路线；有位置图的任务在说明下方配图。
# 只收录核实过的位置：match 关键词全部出现在任务名/文章说明里才套用，
# 对不上就不改说明、不配图，绝不猜位置。img 是仓库内本地文件路径。
TASK_LOCATION_GUIDES = [
    {
        "match": ("智慧长者",),
        "note": "禁阁一层大厅右手边双人门（两人同时点火开门），进档案阁，"
                "正中间方形平台上的智慧长者，点燃重温回忆。",
        "img": "assets/task-locations/vault-archive-wise-grandparent.jpg",
        "alt": "档案阁正中间平台上的智慧长者",
    },
    {
        "match": ("老练音乐家", "需要"),
        "note": "霞谷圆梦村：亭子右边光门进入，老练音乐家在冰面上，"
                "点他头上的图标领任务，按指引完成。",
        "img": "",
        "alt": "",
    },
    {
        "match": ("老练音乐家",),
        "note": "霞谷圆梦村剧场入口左侧塔楼后，沿塔楼后的楼梯上去，"
                "就是老练音乐家，点燃重温回忆。",
        "img": "assets/task-locations/village-theater-mellow-musician.jpg",
        "alt": "圆梦村剧场入口左侧塔楼后楼梯上的老练音乐家",
    },
    {
        "match": ("焦虑渔夫",),
        "note": "暮土大厅右侧码头乘船进藏宝岛礁，焦虑渔夫在主岛左侧岛屿的"
                "礁石背面（需先收集潜海季先祖）。",
        "img": "assets/task-locations/treasure-reef-anxious-angler.jpg",
        "alt": "藏宝岛礁左侧礁石背面的焦虑渔夫路线图",
    },
    {
        "match": ("禁阁四层", "浮空平台"),
        "note": "禁阁四层，雨林星图右边浮空平台上。点燃蜡烛做祈祷动作，"
                "等中间石碑完全变白，先祖出现后重温回忆。",
        "img": "assets/task-locations/vault-meditating-monastic.jpg",
        "alt": "禁阁四层浮空平台石碑路线图",
    },
    {
        "match": ("拱桥左边洞口",),
        "note": "雨林荧光森林（蘑菇图），往出口方向沿河飞，靠近出口的拱桥"
                "左边隧道洞口里是娇嗔搬运工，点燃重温回忆。",
        "img": "assets/task-locations/forest-pouty-porter.jpg",
        "alt": "雨林拱桥左边洞口娇嗔搬运工路线图",
    },
    {
        "match": ("娇嗔搬运工",),
        "note": "雨林荧光森林（蘑菇图），往出口方向沿河飞，靠近出口的拱桥"
                "左边隧道洞口里是娇嗔搬运工，点燃重温回忆。",
        "img": "assets/task-locations/forest-pouty-porter.jpg",
        "alt": "雨林拱桥左边洞口娇嗔搬运工路线图",
    },
    {
        "match": ("树桩旁",),
        "note": "雨林荧光森林（蘑菇图），拱桥右边树桩旁隐蔽洞口，"
                "烧开洞口的黑暗植物进去，躲猫猫拓荒者在洞里，点燃重温回忆。",
        "img": "assets/task-locations/forest-hide-seek-pioneer.jpg",
        "alt": "雨林拱桥右边树桩旁洞口躲猫猫拓荒者路线图",
    },
    {
        "match": ("躲猫猫拓荒者",),
        "note": "雨林荧光森林（蘑菇图），拱桥右边树桩旁隐蔽洞口，"
                "烧开洞口的黑暗植物进去，躲猫猫拓荒者在洞里，点燃重温回忆。",
        "img": "assets/task-locations/forest-hide-seek-pioneer.jpg",
        "alt": "雨林拱桥右边树桩旁洞口躲猫猫拓荒者路线图",
    },
]


def task_location_guide(task, note):
    """任务名/文章说明命中已核实位置时返回路线说明+配图，否则 None。"""
    text = f"{task} {note or ''}"
    for guide in TASK_LOCATION_GUIDES:
        if all(k in text for k in guide["match"]):
            return guide
    return None


def _parse_date_str(date_str):
    """从 "2026年11月30日 星期一 · 国服" 里拆出 (年, 月, 日, 星期, date 对象)。
    解析失败时用北京时间今天，并把整串当作显示日期。"""
    m = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日\s+(\S+)", date_str or "")
    if m:
        y, mo, d, wd = int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4)
        try:
            today = datetime(y, mo, d).date()
        except ValueError:
            today = beijing_today()
        return y, mo, d, wd, today
    today = beijing_today()
    return today.year, today.month, today.day, WEEKDAYS[today.weekday()], today


def _parse_article_event(text, today):
    """解析文章里的一条活动。标题取第一个 '，' 之前（'：' 换成 ' · '），
    其余是描述；只有提到'即将'或未来开始日期时才标'即将开始'。"""
    if "，" in text:
        title, desc = text.split("，", 1)
    else:
        title, desc = text, ""
    title = title.replace("：", " · ")
    status = "进行中"
    if "即将" in text:
        status = "即将开始"
    else:
        m = re.search(r"(\d+)月(\d+)日开始", text)
        if m and (int(m.group(1)), int(m.group(2))) > (today.month, today.day):
            status = "即将开始"
    return title, desc, status


def _extra_event_rows(today):
    """返回 (常驻条目, 有起止日期的条目)，每项是 (标题, 描述, 状态)。
    end 已过的条目不返回。"""
    always, dated = [], []
    for e in EXTRA_EVENTS:
        start, end = e.get("start"), e.get("end")
        if end and today > datetime.strptime(end, "%Y-%m-%d").date():
            continue
        if start and today < datetime.strptime(start, "%Y-%m-%d").date():
            row = (e["title"], e.get("note_upcoming", ""), "即将开始")
        else:
            row = (e["title"], e.get("note_ongoing", ""), "进行中")
        (dated if (start or end) else always).append(row)
    return always, dated


def _event_row(title, desc, status):
    dot = "dot-green" if status == "进行中" else "dot-orange"
    pill = "status-ongoing" if status == "进行中" else "status-upcoming"
    desc_html = f'\n    <p class="event-desc">{desc}</p>' if desc else ""
    return (
        '  <div class="event">\n'
        '    <div class="event-top">\n'
        f'      <span class="dot {dot}"></span>\n'
        f'      <p class="event-title">{title}</p>\n'
        f'      <span class="status-pill {pill}">{status}</span>\n'
        "    </div>"
        f"{desc_html}\n"
        "  </div>"
    )


CSS = """  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: -apple-system, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif; background: #eef3f7; color: #1f2a37; line-height: 1.6; padding-bottom: 36px; }
  a { color: #1f6feb; text-decoration: none; }
  .hero { height: 180px; background:
    radial-gradient(ellipse 55% 45% at 22% 28%, rgba(255,255,255,0.95), rgba(255,255,255,0) 70%),
    radial-gradient(ellipse 45% 38% at 76% 18%, rgba(255,255,255,0.85), rgba(255,255,255,0) 70%),
    radial-gradient(ellipse 70% 55% at 50% 95%, rgba(255,255,255,0.45), rgba(255,255,255,0) 70%),
    linear-gradient(180deg, #a9c9e9 0%, #cfdff0 34%, #fdeec9 68%, #f6c48c 100%); }
  .wrap { max-width: 640px; margin: 0 auto; padding: 0 16px; }
  .card { background: #fff; border-radius: 20px; padding: 22px 20px; box-shadow: 0 2px 14px rgba(30,60,90,0.07); margin-top: 16px; }
  .date-card { margin-top: -56px; position: relative; z-index: 1; text-align: center; }
  .date-big { font-size: 28px; font-weight: 700; line-height: 1.3; }
  .date-sub { color: #7a8a99; font-size: 15px; margin-top: 2px; }
  .badges { display: flex; flex-direction: column; align-items: center; gap: 8px; margin-top: 14px; }
  .badge { display: inline-block; font-size: 13px; font-weight: 600; border-radius: 999px; padding: 4px 14px; }
  .badge-server { background: #e8f1fb; color: #1f6feb; }
  .badge-updated { background: #e6f6ec; color: #1e7d46; }
  .badge-updated .dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: #22a06b; margin-right: 6px; vertical-align: 1px; }
  .badge-pending { background: #fdf0dd; color: #b45309; }
  .badge-pending .dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: #e8820e; margin-right: 6px; vertical-align: 1px; }
  .dash { border: none; border-top: 1px dashed #dbe4ec; margin: 18px 0 14px; }
  .date-note { color: #7a8a99; font-size: 13px; text-align: left; line-height: 1.7; }
  .nav { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 16px; }
  .nav a { background: #fff; border: 1px solid #e2e8f0; color: #1f2a37; border-radius: 999px; padding: 8px 18px; font-size: 14px; font-weight: 600; box-shadow: 0 1px 4px rgba(30,60,90,0.05); }
  .sec-head { display: flex; align-items: flex-start; gap: 12px; margin-bottom: 6px; }
  .icon { flex: none; width: 42px; height: 42px; border-radius: 12px; display: flex; align-items: center; justify-content: center; }
  .icon svg { width: 24px; height: 24px; }
  .icon-blue { background: #e8f1fb; }
  .icon-amber { background: #fdf0dd; }
  .icon-red { background: #fdecea; }
  .icon-grey { background: #e9edf0; }
  .sec-head h2 { font-size: 19px; line-height: 1.3; }
  .sec-head .sub { color: #8a97a5; font-size: 13px; margin-top: 2px; }
  .big { font-size: 24px; font-weight: 700; margin-top: 10px; }
  .desc { color: #5b6b7c; font-size: 14px; margin-top: 4px; line-height: 1.7; }
  .chips { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }
  .chip { background: #f1f5f9; border: 1px solid #e2e8f0; color: #1f2a37; border-radius: 999px; padding: 6px 14px; font-size: 14px; }
  .seasonal-img { width: 100%; border-radius: 12px; margin-top: 14px; display: block; }
  .shard-img { width: 100%; border-radius: 12px; margin-top: 14px; display: block; }
  .tasks-img { width: 100%; border-radius: 12px; margin-top: 14px; display: block; }
  .task-location-img { width: 100%; border-radius: 12px; margin-top: 8px; display: block; }
  .big-img { width: 100%; border-radius: 12px; margin-top: 14px; display: block; }
  .furn-list { display: flex; flex-direction: column; gap: 10px; margin-top: 14px; }
  .furn-row { display: flex; align-items: center; gap: 12px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 12px; padding: 8px 14px 8px 8px; font-size: 15px; }
  .furn-icon { width: 48px; height: 48px; object-fit: contain; flex-shrink: 0; }
  .note { color: #8a97a5; font-size: 13px; margin-top: 10px; }
  .task { display: flex; gap: 12px; padding: 14px 0; }
  .task + .task { border-top: 1px solid #edf1f5; }
  .num { flex: none; width: 28px; height: 28px; border-radius: 50%; background: #1f2a37; color: #fff; font-size: 14px; font-weight: 700; display: flex; align-items: center; justify-content: center; margin-top: 2px; }
  .task-title { font-size: 16px; font-weight: 700; }
  .task-desc { color: #7a8a99; font-size: 13px; margin-top: 2px; line-height: 1.6; }
  .empty { color: #8a97a5; font-size: 15px; padding: 10px 0 4px; }
  .event { padding: 14px 0; }
  .event + .event { border-top: 1px solid #edf1f5; }
  .event-top { display: flex; align-items: center; gap: 10px; }
  .dot { flex: none; width: 10px; height: 10px; border-radius: 50%; }
  .dot-green { background: #22a06b; }
  .dot-orange { background: #e8820e; }
  .event-title { flex: 1; font-size: 16px; font-weight: 700; }
  .status-pill { flex: none; font-size: 12px; font-weight: 600; border-radius: 999px; padding: 3px 12px; }
  .status-ongoing { background: #e6f6ec; color: #1e7d46; }
  .status-upcoming { background: #fdf0dd; color: #b45309; }
  .event-desc { color: #7a8a99; font-size: 13px; margin: 6px 0 0 20px; line-height: 1.6; }
  .foot { text-align: center; color: #8a97a5; font-size: 13px; margin-top: 28px; line-height: 1.9; }
  .foot b { color: #5b6b7c; font-size: 15px; }"""


def render_html(data, date_str, source_url=None, seasonal_img=None, shard_img=None, tasks_img=None, big_img=None):
    tasks = data.get("tasks")
    seasonal_map = data.get("seasonal_map")
    seasonal_spots = data.get("seasonal_spots") or []
    big = data.get("big_candles")
    shard = data.get("shard")
    events = data.get("events") or []

    y, mo, d, wd, today = _parse_date_str(date_str)
    date_big = f"{mo}月{d}日 · {wd}"
    date_full = f"{y}年{mo}月{d}日"
    footer_date = f"数据日期：{date_full}（{wd}）"
    # 有真实数据才算今日已更新；全是待更新时显示待更新，避免误导
    if tasks or seasonal_map or big:
        status_badge = '<span class="badge badge-updated"><span class="dot"></span>今日已更新</span>'
    else:
        status_badge = '<span class="badge badge-pending"><span class="dot"></span>待更新</span>'

    # 每日任务
    if tasks:
        tasks_sub = f"共 {len(tasks)} 条 · 做完即止"
        parts = []
        for i, t in enumerate(tasks, 1):
            # 说明优先用已核实的位置路线（说清楚在哪、怎么走），其次文章里
            # 任务名后面那句（位置/做法），没有才用通用匹配。有位置图就配图。
            note = (data.get("task_notes") or {}).get(t)
            guide = task_location_guide(t, note)
            desc = (guide or {}).get("note") or note or task_description(t)
            desc_html = f'\n      <p class="task-desc">{desc}</p>' if desc else ""
            img_html = ""
            if guide and guide.get("img"):
                img_html = (
                    f'\n      <img class="task-location-img" src="{guide["img"]}"'
                    f' alt="{guide.get("alt") or "任务位置"}">'
                )
            parts.append(
                '  <div class="task">\n'
                f'    <span class="num">{i}</span>\n'
                '    <div>\n'
                f'      <p class="task-title">{t}</p>{desc_html}{img_html}\n'
                "    </div>\n"
                "  </div>"
            )
        tasks_html = "\n".join(parts)
    else:
        tasks_sub = "待更新"
        tasks_html = '  <p class="empty">待更新</p>'
    tasks_img_html = ""
    if tasks_img:
        tasks_img_html = (
            f'\n  <img class="tasks-img" src="{tasks_img}" alt="今日任务位置">'
        )

    # 季节蜡烛（有详细位置就逐条列，没有就只写地图）
    seasonal_sub = f"{SEASON} · 每日轮换一张图"
    if seasonal_map:
        if seasonal_spots:
            seasonal_desc = (
                f"今天的季节蜡烛都在{seasonal_map}，共 {len(seasonal_spots)} 处，"
                "按下面位置依次收集即可。"
            )
            chips = "\n".join(f'    <span class="chip">{s}</span>' for s in seasonal_spots)
            spots_html = f'\n  <div class="chips">\n{chips}\n  </div>'
        else:
            seasonal_desc = f"今天的季节蜡烛都在{seasonal_map}。"
            spots_html = ""
        seasonal_html = (
            f'  <p class="big">{seasonal_map}</p>\n'
            f'  <p class="desc">{seasonal_desc}</p>'
            f"{spots_html}"
        )
    else:
        seasonal_html = '  <p class="empty">待更新</p>'
    seasonal_img_html = ""
    if seasonal_img:
        seasonal_img_html = (
            f'\n  <img class="seasonal-img" src="{seasonal_img}" alt="今日季节蜡烛位置">'
        )
    seasonal_note = ""
    if source_url:
        seasonal_note = (
            '\n  <p class="note">季蜡详细位置图见'
            f'<a href="{source_url}" target="_blank" rel="noopener">九游今日攻略</a></p>'
        )

    # 大蜡烛：全图只在 is_full 时写，否则只列地图
    if big and (big.get("maps") or big.get("is_full")):
        is_full = big.get("is_full")
        maps = big.get("maps") or []
        if is_full:
            big_sub = "今天有 · 全图都有"
            big_name = "全图大蜡烛"
            big_desc = "今天全图都有大蜡烛，跑图时顺路收掉即可。"
        else:
            big_sub = "今天有 · 在以下地图"
            big_name = "、".join(maps)
            big_desc = f"今天的大蜡烛在{big_name}，跑图时顺路收掉即可。"
        chips = "\n".join(f'    <span class="chip">{m}</span>' for m in maps)
        chips_html = f'\n  <div class="chips">\n{chips}\n  </div>' if maps else ""
        big_html = (
            f'  <p class="big">{big_name}</p>\n'
            f'  <p class="desc">{big_desc}</p>'
            f"{chips_html}"
        )
    else:
        big_sub = "待更新"
        big_html = '  <p class="empty">待更新</p>'
    big_img_html = ""
    if big_img:
        big_img_html = (
            f'\n  <img class="big-img" src="{big_img}" alt="今日大蜡烛位置">'
        )

    # 落石：没有就不写；解析失败写待更新。红石和黑石都显示，黑石用灰色。
    shard_html = ""
    if isinstance(shard, dict) or shard == "UNKNOWN":
        if isinstance(shard, dict):
            times = shard.get("times") or []
            times_chips = "\n".join(f'    <span class="chip">{t}</span>' for t in times)
            times_html = f'\n  <div class="chips">\n{times_chips}\n  </div>' if times else ""
            shard_img_html = (
                f'\n  <img class="shard-img" src="{shard_img}" alt="落石位置">'
                if shard_img else ""
            )
            shard_body = (
                f'  <p class="big">{shard.get("location", "")}</p>{times_html}{shard_img_html}'
            )
            if shard.get("kind") == "黑石":
                shard_title = "黑石"
                shard_icon = ICON_SHARD_BLACK
                shard_icon_cls = "icon-grey"
            else:
                shard_title = "红石"
                shard_icon = ICON_SHARD
                shard_icon_cls = "icon-red"
        else:
            shard_body = '  <p class="empty">待更新</p>'
            shard_title = "红石"
            shard_icon = ICON_SHARD
            shard_icon_cls = "icon-red"
        shard_html = (
            '\n  <section class="card" id="shard">\n'
            '    <div class="sec-head">\n'
            f'      <span class="icon {shard_icon_cls}">{shard_icon}</span>\n'
            '      <div>\n'
            f'        <h2>{shard_title}</h2>\n'
            '        <p class="sub">落石提醒</p>\n'
            '      </div>\n'
            '    </div>\n'
            f"{shard_body}\n"
            '  </section>'
        )

    # 活动：常驻条目在前，文章里的活动在中间，有起止日期的条目在最后
    always_extra, dated_extra = _extra_event_rows(today)
    event_rows = []
    for title, desc, status in always_extra:
        event_rows.append(_event_row(title, desc, status))
    for ev in events:
        title, desc, status = _parse_article_event(ev, today)
        event_rows.append(_event_row(title, desc, status))
    for title, desc, status in dated_extra:
        event_rows.append(_event_row(title, desc, status))
    if event_rows:
        events_html = "\n".join(event_rows)
    else:
        events_html = '  <p class="empty">待更新</p>'

    # 本周家具：筑巢工坊家具柜台，每周刷新、13 周一轮
    # items 里每件可以是字符串（只有名字）或 {"name": ..., "img": ...}（带图标）
    furniture = data.get("furniture")
    if furniture and furniture.get("items"):
        week = furniture.get("week", "")
        furn_sub = f"{week} · 每周刷新" if week else "每周刷新"
        furn_rows = []
        for it in furniture["items"]:
            if isinstance(it, dict):
                name, img = it.get("name", ""), it.get("img", "")
            else:
                name, img = it, ""
            if img:
                furn_rows.append(
                    '  <div class="furn-row">\n'
                    f'    <img class="furn-icon" src="{img}" alt="{name}">\n'
                    f'    <span>{name}</span>\n'
                    "  </div>"
                )
            else:
                furn_rows.append(f'    <span class="chip">{name}</span>')
        furn_items_html = "\n".join(furn_rows)
        # 有图标时用列表排版，没图标时用 chips 排版
        if any(isinstance(it, dict) and it.get("img") for it in furniture["items"]):
            furniture_html = f'\n  <div class="furn-list">\n{furn_items_html}\n  </div>'
        else:
            furniture_html = f'\n  <div class="chips">\n{furn_items_html}\n  </div>'
        refresh_note = ""
        if furniture.get("refresh_in"):
            refresh_note = (
                f'\n  <p class="sub" style="margin-top:10px">'
                f'距离下次刷新还 {furniture["refresh_in"]}</p>'
            )
        furniture_html += refresh_note
    else:
        furn_sub = "待更新"
        furniture_html = '  <p class="empty">待更新</p>'

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Sky 每日情报</title>
<style>
{CSS}
</style>
</head>
<body>
<div class="hero"></div>
<div class="wrap">
  <div class="card date-card">
    <p class="date-big">{date_big}</p>
    <p class="date-sub">Sky 每日情报</p>
    <div class="badges">
      <span class="badge badge-server">国服</span>
      {status_badge}
    </div>
    <hr class="dash">
    <p class="date-note">{date_full} · 每天早上更新一次，打开这个链接就是当天最新的一份，不用重新发链接。</p>
  </div>

  <nav class="nav">
    <a href="#tasks">每日任务</a>
    <a href="#seasonal">季节蜡烛</a>
    <a href="#big">大蜡烛</a>
    <a href="#events">活动</a>
    <a href="#furniture">家具</a>
  </nav>

  <section class="card" id="tasks">
    <div class="sec-head">
      <span class="icon icon-blue">{ICON_TASKS}</span>
      <div>
        <h2>每日任务</h2>
        <p class="sub">{tasks_sub}</p>
      </div>
    </div>
{tasks_html}{tasks_img_html}
  </section>

  <section class="card" id="seasonal">
    <div class="sec-head">
      <span class="icon icon-amber">{ICON_SEASONAL}</span>
      <div>
        <h2>季节蜡烛</h2>
        <p class="sub">{seasonal_sub}</p>
      </div>
    </div>
{seasonal_html}{seasonal_img_html}{seasonal_note}
  </section>

  <section class="card" id="big">
    <div class="sec-head">
      <span class="icon icon-amber">{ICON_BIG}</span>
      <div>
        <h2>大蜡烛</h2>
        <p class="sub">{big_sub}</p>
      </div>
    </div>
{big_html}{big_img_html}
  </section>
{shard_html}
  <section class="card" id="events">
    <div class="sec-head">
      <span class="icon icon-blue">{ICON_EVENTS}</span>
      <div>
        <h2>活动</h2>
        <p class="sub">进行中与即将开始</p>
      </div>
    </div>
{events_html}
  </section>

  <section class="card" id="furniture">
    <div class="sec-head">
      <span class="icon icon-amber">{ICON_BIG}</span>
      <div>
        <h2>本周家具</h2>
        <p class="sub">{furn_sub}</p>
      </div>
    </div>
{furniture_html}
  </section>

  <p class="foot"><b>Sky 每日情报 · 国服</b><br>每天早上更新 · 链接不变，刷新即可看到最新一天<br>{footer_date}</p>
</div>
</body>
</html>
"""
    return html


def _apply_shard_schedule(data, today):
    """把国服提前落石排期并进文章数据。
    文章里解析到了落石（红石或黑石）就以文章为准（具体落点最准）；
    文章没解析到落石（shard 为 None：无落石）就用排期；
    文章和排期类型不一致时往 stderr 记一条警告，但仍以文章为准。"""
    sched = netease_shard_for_date(today)
    shard = data.get("shard")
    if isinstance(shard, dict):
        if sched is None or sched.get("kind") != shard.get("kind"):
            print(
                f"[fetch_daily] 警告：文章落石是{shard.get('kind')}，"
                f"排期是{sched.get('kind') if sched else '无落石'}，以文章为准",
                file=sys.stderr, flush=True,
            )
        return data
    if shard is None:
        data["shard"] = sched
        if sched is not None:
            log(f"文章没给落石，用国服排期：{sched['kind']} {sched['location']}")
    return data


def _no_article_data(today):
    """两个来源都没有当天文章时的数据：其余字段全待更新，落石用国服排期。"""
    return {
        "tasks": None,
        "seasonal_map": None,
        "seasonal_spots": None,
        "big_candles": None,
        "shard": netease_shard_for_date(today),
        "events": [],
    }


def fetch_today_data(today):
    """先找九游（主源），九游没有今天的文章才找 233乐园（第二备选），
    233 也没有再找荣耀社区（第三备选）。
    落石一律再过一遍国服提前排期（见 _apply_shard_schedule）。
    返回 (data, url, html)；三个来源都没有时也返回一份数据
    （其余字段全是 None，只有落石来自排期），url/html 为 None。"""
    m, d = today.month, today.day
    url, series = discover_article(m, d)
    if url:
        log(f"找到今天的文章（九游{series}）：{url}")
        html = fetch(url)
        text = article_text(html)
        data = parse_article_text(text, today)
        if data is not None:
            return _apply_shard_schedule(data, today), url, html
        log("九游文章发布日期不是今天，弃用，改试 233乐园")
    else:
        log("新闻列表里没找到今天的攻略文章，改试 233乐园")
    # 233乐园：逐个试候选帖子，跳过已删的死链
    for leyuan_url in discover_233_article(m, d):
        log(f"试 233乐园：{leyuan_url}")
        data, html = _parse_233_article(leyuan_url, today)
        if data is not None:
            log(f"找到今天的文章（233乐园）：{leyuan_url}")
            return _apply_shard_schedule(data, today), leyuan_url, html
    log("233乐园没有可用的今天文章，改试荣耀")
    honor_url = discover_honor_article(m, d)
    if not honor_url:
        log("九游、233乐园和荣耀都没有今天的攻略文章，用国服排期补落石")
        return _no_article_data(today), None, None
    log(f"找到今天的文章（荣耀）：{honor_url}")
    data, html = _parse_honor_article(honor_url, today)
    if data is None:
        log("荣耀文章解析失败或日期不对，用国服排期补落石")
        return _no_article_data(today), None, None
    return _apply_shard_schedule(data, today), honor_url, html


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="index.html")
    ap.add_argument("--date", default=None, help="YYYY-MM-DD（默认今天，北京时间）")
    ap.add_argument("--test-data", default=None, help="用 JSON 数据直接生成，不联网")
    ap.add_argument("--parse-file", default=None, help="只解析一篇已保存的文章文本并打印 JSON")
    ap.add_argument("--article-url", default=None, help="直接解析指定文章 URL")
    ap.add_argument("--wechat-url", default=None,
                    help="微信公众号文章 URL：只下载配图到 assets/ 并打印 JSON，不生成 index.html")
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
        shard_img = data.pop("shard_img", None)
        tasks_img = data.pop("tasks_img", None)
        big_img = data.pop("big_img", None)
        html = render_html(data, date_line(today), source_url, seasonal_img, shard_img, tasks_img, big_img)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(html)
        log(f"已按测试数据生成 {args.out}")
        return 0

    if args.wechat_url or (args.article_url and "mp.weixin.qq.com" in args.article_url):
        # 微信文章模式：只下载配图 + 解析落石，不生成 index.html
        wechat_url = args.wechat_url or args.article_url
        return run_wechat_mode(wechat_url, args.out, today)

    data, url, html = None, None, None
    try:
        if args.article_url:
            url = args.article_url
            if "community-cn.honor.com" in url:
                data, html = _parse_honor_article(url, today)
            else:
                html = fetch(url)
                text = article_text(html)
                data = parse_article_text(text, today)
        else:
            # 微信优先规则：若今天的页面已是微信来源（Reed 发了链接并已推送），
            # 定时任务不再用九游覆盖，避免把微信的图冲掉。
            # 若 8 点前没收到微信链接，页面还是昨天/九游的，照常走九游。
            out_path = os.path.abspath(args.out)
            if os.path.exists(out_path):
                try:
                    with open(out_path, encoding="utf-8") as f:
                        existing = f.read()
                    today_str = f"{today.year}年{today.month}月{today.day}日"
                    if today_str in existing and "mp.weixin.qq.com" in existing:
                        log(f"今日页面已是微信来源（{today_str}），跳过九游抓取")
                        return 0
                    # 手动修正保护：若今天的页面已被人工按游戏内实际改过
                    # （页面里带有“手动修正”标记），定时任务不再用文章覆盖，
                    # 避免把改对的任务又冲回转载文章的错版。
                    if today_str in existing and "手动修正" in existing:
                        log(f"今日页面已手动修正（{today_str}），跳过九游抓取")
                        return 0
                except Exception as e:
                    log(f"读取现有页面失败，继续抓取：{e}")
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
    shard_img = None
    big_img = None
    if html and data is not None:
        out_dir = os.path.dirname(os.path.abspath(args.out))
        # 记录下载前三张图的状态，下载后没变的说明是昨天的旧图
        # （文章没配图或下载失败时 download_* 会保留旧图并返回其路径）。
        def _img_state(name):
            for ext in ("jpg", "png"):
                p = os.path.join(out_dir, "assets", f"{name}.{ext}")
                if os.path.exists(p):
                    st = os.stat(p)
                    return (st.st_mtime_ns, st.st_size)
            return None
        _before = {n: _img_state(n) for n in ("seasonal", "bigcandles", "shard")}
        seasonal_img = download_seasonal_image(parse_seasonal_image_url(html), out_dir)
        # 大蜡烛位置图：九游 GM 文章大蜡小节第一张就是四格拼图（当天所有大蜡堆），
        # 00:00 系列没有配图时返回 None，卡片只显示文字。
        big_img = download_big_image(parse_big_image_url(html), out_dir)
        # 家具图标：文章只给文字，图标按中文名从仓库 assets/furniture/ 里配，
        # 有文件的才显示图标，没文件的保持文字。
        if data.get("furniture"):
            data["furniture"] = attach_furniture_icons(data["furniture"], out_dir)
        # 落石图：只有今天确实有落石（文章或排期给了 dict）才取；
        # 没文章（排期）时没有图可取，卡片只显示文字，不编造。
        if isinstance(data.get("shard"), dict):
            shard_img = download_shard_image(parse_shard_image_url(html), out_dir)
        # 多方核对补图（2026-12-16 Reed 要求）：主源文章没配图/下载失败时，
        # 三张图会留着昨天的旧图冒充今天的。先去其他来源（233/荣耀）
        # 的当天文章里找图补上；补不到就宁可页面不显示图，也不显示错地图的旧图
        # （文件本身不删，只是不引用）。
        _stale = {n for n in ("seasonal", "bigcandles", "shard")
                  if _img_state(n) == _before[n] and _before[n] is not None}
        if _stale and not args.article_url:
            log(f"主源没拿到新图：{sorted(_stale)}，去其他来源补图")
            _parsers = {"seasonal": (parse_seasonal_image_url, download_seasonal_image),
                        "bigcandles": (parse_big_image_url, download_big_image),
                        "shard": (parse_shard_image_url, download_shard_image)}
            _alt_urls = []
            try:
                _alt_urls += discover_233_article(today.month, today.day)
            except Exception as e:
                log(f"233 发现失败：{e}")
            try:
                _hu = discover_honor_article(today.month, today.day)
                if _hu:
                    _alt_urls.append(_hu)
            except Exception as e:
                log(f"荣耀发现失败：{e}")
            for _alt in _alt_urls:
                if not _stale:
                    break
                if _alt == url:
                    continue
                try:
                    _alt_html = fetch(_alt)
                except Exception as e:
                    log(f"补图来源抓取失败 {_alt}：{e}")
                    continue
                for _name in list(_stale):
                    _parse, _dl = _parsers[_name]
                    _img_url = _parse(_alt_html)
                    if _img_url:
                        _dl(_img_url, out_dir)
                        if _img_state(_name) != _before[_name]:
                            log(f"已从 {_alt} 补上 {_name} 图")
                            _stale.discard(_name)
            if "seasonal" in _stale:
                log("季蜡图仍是旧图，页面不显示，避免错地图")
                seasonal_img = None
            if "bigcandles" in _stale:
                log("大蜡图仍是旧图，页面不显示，避免错地图")
                big_img = None
            if "shard" in _stale:
                log("落石图仍是旧图，页面不显示，避免错地点")
                shard_img = None
    # 文章没给落石图时，用该落点的参考图（如果有）；文章图优先，参考图只做备用。
    # 参考图也要下载到本地 assets/ 再引用，不用外链——外链在微信内置浏览器里加载不出来。
    if shard_img is None and isinstance(data.get("shard"), dict):
        ref_url = SHARD_REF_IMAGES.get(data["shard"].get("location"))
        if ref_url:
            out_dir = os.path.dirname(os.path.abspath(args.out))
            shard_img = download_shard_image(ref_url, out_dir)
    html = render_html(data, date_line(today), url, seasonal_img, shard_img, None, big_img)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(html)
    log(f"已生成 {args.out}（任务={data.get('tasks')}, 季蜡={data.get('seasonal_map')}, "
        f"大蜡={data.get('big_candles')}, 红石={data.get('shard')}, 活动={len(data.get('events') or [])} 条，"
        f"季蜡图={seasonal_img}，落石图={shard_img}，大蜡图={big_img}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
