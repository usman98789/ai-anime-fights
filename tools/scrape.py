#!/usr/bin/env python3
"""Finds AI anime fight clips on TikTok, YouTube and Instagram. Free: no API keys, no logins.

  python3 scrape.py config.json OUTDIR

Writes OUTDIR/data/clips.json, OUTDIR/data/meta.json, OUTDIR/t/<clip>.webp and updates
config.json with newly found creators.

TikTok     hashtag embeds discover pages -> yt-dlp reads each page's last 30 posts
YouTube    yt-dlp search + Shorts search discover channels -> uploads playlist, last 30
Instagram  public profile embeds (about 6 latest posts) -> each reel's embed has views + length
Outlier    views / median views of that page's other recent posts
"""
import io, json, os, re, statistics, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import yt_dlp
from curl_cffi import requests as creq
from PIL import Image

CFG = json.load(open(sys.argv[1]))
# optional third argument: requests.json from the dashboard's database {"pages": [links or handles], "hidden": [clip keys]}
if len(sys.argv) > 3 and os.path.exists(sys.argv[3]):
    REQ = json.load(open(sys.argv[3]))
    CFG["hide"] = list(dict.fromkeys(CFG.get("hide", []) + [str(x) for x in REQ.get("hidden", [])]))
    for link in REQ.get("pages", []):
        link = str(link).strip()
        for key, rx in (("tiktok", r"tiktok\.com/@([\w.]+)"), ("instagram", r"instagram\.com/([\w.]+)/?(?:\?|$)"), ("youtube", r"youtube\.com/(?:channel/(UC[\w-]{22})|(@[^/?\s]+))")):
            m = re.search(rx, link)
            if m:
                v = next(g for g in m.groups() if g)
                if v not in CFG[key]:
                    CFG[key].insert(0, v)
OUT = sys.argv[2]
NOW = time.time()
LIMIT_CLIPS, TW, TH = 600, 288, 360
OLD = {r["p"] + r["id"]: r for r in json.load(open(f"{OUT}/data/clips.json"))} if os.path.exists(f"{OUT}/data/clips.json") else {}
log = lambda *a: print(*a, file=sys.stderr, flush=True)

# ---------- what counts as an AI anime fight ----------
AI = re.compile(r"(\bai\b|#ai|\bia\b|ai(anime|fight|video|animation|generated|art)|kling|seedance|higgsfield|hailuo|\bsora\b|happywan|\bvidu\b|\bveo ?\d|\bwan ?\d|artificial intelligence|人工智能)", re.I)
FIGHT = re.compile(r"(\bv\.?s\.?\b|versus|\w+vs\w+|fight|battle|\bduel|clash|defeat|destroy|\bsaves?\b|\bsaved\b|showdown|sakuga|\bbeats?\b|stops?\b|stopped|bullied|helped .{0,30}(kill|beat|defeat)|destruye|derrota|salva\b|rematch|\bpelea|\bcontra\b|\bluta\b|combat)", re.I)
NAMES = ("goku vegeta gohan broly frieza jiren beerus gogeta vegito trunks piccolo naruto sasuke madara itachi kakashi minato obito "
 "luffy zoro sanji shanks kaido mihawk akainu blackbeard usopp ichigo aizen yhwach ulquiorra kenpachi gojo sukuna toji yuji megumi mahoraga jogo "
 "tanjiro rengoku akaza muzan zenitsu kokushibo giyu yoriichi nezuko saitama garou genos boros jinwoo jin-woo thragg invincible omni-man omniman "
 "conquest battlebeast eren levi mikasa reiner titan denji makima reze asta yami meliodas escanor natsu deku bakugo todoroki \"all might\" "
 "killua gon hisoka meruem netero baki yujiro hanma ippo takamura kenshin guts berserk griffith jotaro dio giorno frieren fern spawn "
 "ryu akuma chun-li guile zangief raiden scorpion sub-zero kratos dante vergil sephiroth cloud alucard seiya simon gilgamesh saber "
 "dandadan okarun momo anos rimuru cid").split()
ANIME = re.compile(r"(anime|manga|manhwa|dragon ?ball|\bdbz?s?\b|one ?piece|one ?punch|jujutsu|\bjjk\b|bleach|demon ?slayer|solo ?leveling|chainsaw|attack on titan|\baot\b|otaku|sakuga|shonen|アニメ|" + "|".join(rf"\b{re.escape(n)}" for n in NAMES if '"' not in n and len(n) > 2) + ")", re.I)
SKIP = re.compile(r"(tutorial|how (to|i) |full (guide|course)|free prompt|prompt (below|in)|comment ['\"“]|best ai (tool|video)|review|reacts?\b|reaction|asked ai|chatgpt|podcast|\bnews\b|gameplay|tier list|trailer|top \d+ ai)", re.I)


def signals(t):
    return bool(AI.search(t)), bool(FIGHT.search(t)), bool(ANIME.search(t))


def mark(posts, seed):
    """Flag each post of one page. A page that mostly posts AI anime earns looser rules for captions that say little."""
    n = len(posts) or 1
    sg = [signals(p["text"]) for p in posts]
    ai, an = sum(s[0] for s in sg) / n, sum(s[2] for s in sg) / n
    core = sum(all(s) for s in sg) / n
    for p, (a, f, m) in zip(posts, sg):
        a = a or seed or bool(AI.search(p["by"].replace(".", " ").replace("_", " ") + " " + p["name"]))
        ok = f and (a or ai >= .3) and (m or an >= .4)
        ok = ok or (a and m and core >= .5)
        ok = ok or (seed and core >= .3 and (m or f))
        ok = ok and not SKIP.search(p["text"]) and not ((p.get("len") or 0) > 720)
        p["fight"] = ok or any(p["id"] in u for u in CFG["always"])
    return posts


def score(posts):
    """Outlier = views over the median of the page's other recent posts (needs 4 others)."""
    for p in posts:
        rest = [q["views"] for q in posts if q is not p and q.get("views")]
        p["med"] = int(statistics.median(rest)) if len(rest) >= 4 else None
        p["out"] = round(p["views"] / max(p["med"], 50), 2) if p["med"] is not None and p.get("views") else None
    return posts


def pool(fn, items, n):
    def safe(x):
        try:
            return fn(x)
        except Exception as e:
            log("  skip", str(x)[:60], repr(e)[:110])
            return None
    with ThreadPoolExecutor(n) as ex:
        return [r for r in ex.map(safe, items) if r]


def sess():
    s = creq.Session(impersonate="chrome")
    return s


def flat(url, n):
    o = dict(quiet=True, no_warnings=True, extract_flat="in_playlist", playlist_items=f"1:{n}", ignoreerrors=True, socket_timeout=20,
             extractor_args={"youtubetab": {"approximate_date": [""]}}, logger=type("L", (), dict(debug=lambda *a: 0, info=lambda *a: 0, warning=lambda *a: 0, error=lambda *a: 0))())
    with yt_dlp.YoutubeDL(o) as y:
        return y.extract_info(url, download=False) or {}


# ---------- TikTok ----------
def tt_tag(tag):
    t = sess().get(f"https://www.tiktok.com/embed/tag/{tag}", timeout=25).text
    m = re.search(r'__FRONTITY_CONNECT_STATE__"[^>]*>(.*?)</script>', t, re.S)
    out = []
    for k, v in json.loads(m[1])["source"]["data"].items():
        if "/tag/" in k:
            out += [(x["authorUniqueId"], x.get("desc", "")) for x in v.get("videoList") or [] if x.get("authorUniqueId")]
    return out


def tt_user(h):
    d = flat(f"https://www.tiktok.com/@{h}", 60)
    ps = []
    for e in d.get("entries") or []:
        if not e or not e.get("duration"):
            continue
        th = {t["id"]: t["url"] for t in e.get("thumbnails") or []}
        ps.append(dict(p="tt", id=e["id"], text=e.get("description") or e.get("title") or "", by=h, name=e.get("channel") or h,
                       url=f"https://www.tiktok.com/@{h}/video/{e['id']}", views=e.get("view_count"), likes=e.get("like_count"),
                       len=e.get("duration"), at=e.get("timestamp"), thumbs=[th[k] for k in ("cover", "originCover") if k in th] or list(th.values())[:1]))
    return ps


# ---------- YouTube ----------
def yt_search(q):
    q, sp = q
    d = flat(f"https://www.youtube.com/results?search_query={creq.compat.quote(q) if hasattr(creq,'compat') else q.replace(' ','+')}&sp={sp}", 40)
    return [(e["channel_id"], e.get("title") or "", (e.get("uploader_id") or "").lstrip("@")) for e in d.get("entries") or [] if e and e.get("channel_id")]


def find(o, k):
    if isinstance(o, dict):
        for a, b in o.items():
            if a == k:
                yield b
            else:
                yield from find(b, k)
    elif isinstance(o, list):
        for b in o:
            yield from find(b, k)


def yti(ep, **k):
    body = {"context": {"client": {"clientName": "WEB", "clientVersion": "2.20261215.01.00", "hl": "en", "gl": "US"}}, **k}
    return creq.post(f"https://www.youtube.com/youtubei/v1/{ep}?prettyPrint=false", json=body, timeout=25, impersonate="chrome").json()


def yt_shorts(q):
    out = []
    for l in find(yti("search", query=q, params="EgIQCQ=="), "shortsLockupViewModel"):
        i = next((e.get("videoId") for e in find(l, "reelWatchEndpoint")), None)
        ti = l["overlayMetadata"]["primaryText"]["content"]
        if i and all(signals(ti + " " + q)[1:]):
            out.append(i)
    return out


def yt_short_channel(i):
    t = json.dumps(yti("reel/reel_item_watch", playerRequest={"videoId": i}, params="CAYwAg=="))
    m = re.search(r'"browseId": "(UC[\w-]{22})"', t)
    return m and (m[1], "", "")


def yt_channel(c):
    d = flat(f"https://www.youtube.com/playlist?list=UU{c[2:]}", 50)
    ps = []
    for e in d.get("entries") or []:
        if not e or not e.get("duration"):
            continue
        i = e["id"]
        ps.append(dict(p="yt", id=i, text=(e.get("title") or "") + " " + (e.get("description") or ""), title=e.get("title"),
                       by=(e.get("uploader_id") or "").lstrip("@") or c, name=e.get("channel") or c, cid=c,
                       url=f"https://www.youtube.com/watch?v={i}", views=e.get("view_count"), likes=None, len=e.get("duration"), at=e.get("timestamp"),
                       thumbs=[f"https://i.ytimg.com/vi/{i}/oar2.jpg", f"https://i.ytimg.com/vi/{i}/hqdefault.jpg"]))
    return ps


# ---------- Instagram ----------
IG = {"bad": 0}


def ig_profile(h):
    if IG["bad"] > 12:
        return None
    x = sess().get(f"https://www.instagram.com/{h}/embed/", timeout=25)
    time.sleep(.6)
    if x.status_code == 429:
        IG["bad"] += 1
        return None
    m = re.search(r'"contextJSON":"((?:[^"\\]|\\.)*)"', x.text)
    if not m:
        return None
    c = json.loads(json.loads('"' + m[1] + '"'))["context"]
    ps = []
    for w in c.get("graphql_media") or []:
        g = w["shortcode_media"]
        if not g.get("is_video"):
            continue
        cap = " ".join(e["node"]["text"] for e in g["edge_media_to_caption"]["edges"])
        ps.append(dict(p="ig", id=g["shortcode"], text=cap, by=h, name=c.get("full_name") or h, url=f"https://www.instagram.com/reel/{g['shortcode']}/",
                       views=None, likes=g["edge_liked_by"]["count"] or None, len=None, at=g.get("taken_at_timestamp"), thumbs=[g["display_url"]], hid=bool(g.get("like_and_view_counts_disabled"))))
    return ps


def ig_reel(p):
    """Views and length live in the reel's own embed page."""
    x = sess().get(f"https://www.instagram.com/reel/{p['id']}/embed/captioned/", timeout=25)
    time.sleep(.4)
    v = re.search(r'video_view_count\\*":(\d+)', x.text)
    d = re.search(r'video_duration\\*":([\d.]+)', x.text)
    p["views"] = int(v[1]) if v else None
    p["len"] = round(float(d[1])) if d else None
    return p


def single(url):
    """One clip by link, for pages that can't be listed."""
    with yt_dlp.YoutubeDL(dict(quiet=True, no_warnings=True, noprogress=True, skip_download=True, ignore_no_formats_error=True)) as y:
        e = y.extract_info(url, download=False)
    pl = "ig" if "instagram" in url else "tt" if "tiktok" in url else "yt"
    by = (e.get("uploader") if pl == "tt" else e.get("channel") if pl == "ig" else (e.get("uploader_id") or "").lstrip("@")) or "unknown"
    p = dict(p=pl, id=e["id"], text=e.get("description") or e.get("title") or "", by=by, name=e.get("channel") or by, url=url, views=e.get("view_count"),
             likes=e.get("like_count"), len=round(e["duration"]) if e.get("duration") else None, at=e.get("timestamp"),
             thumbs=[e["thumbnail"]] if e.get("thumbnail") else [], fight=True, med=None, out=None)
    if pl == "ig":
        ig_reel(p)
    return p


# ---------- thumbnails ----------
def unbar(im):
    """Cut black letterbox bars so the picture fills the card."""
    g = im.convert("L").resize((1, 100), Image.BOX)
    px = [g.getpixel((0, y)) for y in range(100)]
    rows = [y for y in range(100) if px[y] > 24]
    if rows and 20 < rows[-1] - rows[0] < 72 and max(px[:max(rows[0], 1)] + px[rows[-1] + 1:] or [99]) <= 24:
        im = im.crop((0, int((rows[0] + 1) / 100 * im.height), im.width, int(rows[-1] / 100 * im.height)))
    return im


def thumb(p):
    k = p["p"] + p["id"]
    if k in OLD and os.path.exists(f"{OUT}/t/{k}.webp"):
        p["wide"] = OLD[k]["w"]
        return k, None
    for u in p["thumbs"]:
        try:
            x = creq.get(u, timeout=20, impersonate="chrome")
            if x.status_code != 200 or len(x.content) < 1500:
                continue
            im = Image.open(io.BytesIO(x.content)).convert("RGB")
            if "hqdefault" in u:  # 4:3 frame with bars above and below
                im = im.crop((0, int(im.height * .125), im.width, int(im.height * .875)))
            im = unbar(im)
            w, h = im.size
            p["wide"] = w > h
            if w / h > TW / TH:
                nw = int(h * TW / TH); im = im.crop(((w - nw) // 2, 0, (w + nw) // 2, h))
            else:
                nh = int(w * TH / TW); top = int((h - nh) * .4); im = im.crop((0, top, w, top + nh))
            return p["p"] + p["id"], im.resize((TW, TH), Image.LANCZOS)
        except Exception:
            pass


def yt_resolve(c):
    if c.startswith("@"):
        return flat(f"https://www.youtube.com/{c}/videos", 1).get("channel_id")
    return c


def main():
    CFG["youtube"] = list(dict.fromkeys(pool(yt_resolve, CFG["youtube"], 4)))
    # discover
    hits = pool(tt_tag, CFG["tags"], 5)
    tt = {h: 9 for h in CFG["tiktok"]}
    for r in hits:
        for h, d in r:
            a, f, m = signals(d)
            if f and (a or m) and not SKIP.search(d):
                tt[h] = tt.get(h, 0) + (2 if a and m else 1)
    tt = {h: s for h, s in tt.items() if h not in CFG["block"]}
    users = sorted(tt, key=lambda h: -tt[h])[:CFG.get("max_tiktok", 140)]
    log("tiktok tags", len(hits), "pages", len(users))

    sps = ["EgYIBBABGAE%3D", "CAMSBggEEAEYAQ%3D%3D", "CAMSBggDEAEYAQ%3D%3D"]
    ch, ytname = {c: 9 for c in CFG["youtube"]}, {}
    res = pool(yt_search, [(q, s) for q in CFG["queries"] for s in sps], 5)
    for r in res:
        for c, t, h in r:
            a, f, m = signals(t)
            if f and a and m and not SKIP.search(t):
                ch[c] = ch.get(c, 0) + 1; ytname[c] = h
    sh = list(dict.fromkeys(i for r in pool(yt_shorts, CFG["queries"], 4) for i in r))[:160]
    for c in pool(yt_short_channel, sh, 6):
        ch[c[0]] = ch.get(c[0], 0) + 1
    chans = [c for c in sorted(ch, key=lambda c: -ch[c]) if c not in CFG["block"]][:CFG.get("max_youtube", 140)]
    log("youtube searches", len(res), "shorts", len(sh), "channels", len(chans))

    # read every page
    pages = []
    for r in pool(tt_user, users, 6):
        pages.append(score(mark(r, r[0]["by"] in CFG["tiktok"])) if r else [])
    n_tt = sum(p["fight"] for g in pages for p in g); log("tiktok fights", n_tt)
    yp = []
    for r in pool(yt_channel, chans, 6):
        yp.append(score(mark(r, r[0]["cid"] in CFG["youtube"])))
    log("youtube fights", sum(p["fight"] for g in yp for p in g))

    # instagram: known pages, then the same handles the fight pages use elsewhere
    good = [g for g in pages + yp if sum(p["fight"] for p in g) >= 2]
    good.sort(key=lambda g: -max(p["views"] or 0 for p in g if p["fight"]))
    guess = [g[0]["by"] for g in good]
    ment = {}
    for g in good:
        for p in g:
            if p["fight"]:
                for h in re.findall(r"@([\w.]{3,30})", p["text"]):
                    ment[h.strip(".").lower()] = ment.get(h.strip(".").lower(), 0) + 1
    guess += sorted(ment, key=lambda h: -ment[h])[:40]
    handles = [h for h in dict.fromkeys(CFG["instagram"] + guess) if re.fullmatch(r"[\w.]{2,30}", h) and h not in CFG["block"]][:CFG.get("max_instagram", 200)]
    ip = []
    for r in pool(ig_profile, handles, 3):
        mark(r, r[0]["by"] in CFG["instagram"])
        if any(p["fight"] for p in r):
            ip.append(r)
    todo = [p for g in ip for p in g]
    pool(ig_reel, todo, 3)
    for g in ip:
        score(g)
    log("instagram tried", len(handles), "pages", len(ip), "fights", sum(p["fight"] for g in ip for p in g), "rate-limited", IG["bad"])

    allp = pages + yp + ip
    clips = {p["p"] + p["id"]: p for g in allp for p in g if p["fight"] and (p.get("views") or p["p"] == "ig") and (p.get("at") or NOW) > NOW - 200 * 86400}
    for p in pool(single, [u for u in CFG["always"] if not any(c["id"] in u for c in clips.values())], 3):
        clips[p["p"] + p["id"]] = p
    hide = set(CFG.get("hide", []))
    clips = [p for p in clips.values() if p["p"] + p["id"] not in hide and (p["p"] == "ig" or (p["views"] or 0) >= 500 or (p["out"] or 0) >= 5 or any(p["id"] in u for u in CFG["always"]))]
    # keep the best of each platform so one doesn't crowd the others out
    rank = lambda p: 1e12 if any(p["id"] in u for u in CFG["always"]) else (p["views"] or 0) * (1 + min(p["out"] or 1, 20) / 10) * (2 if (p.get("at") or 0) > NOW - 4 * 86400 else 1)
    keep = []
    for pl, cap in (("tt", 300), ("yt", 220), ("ig", 100)):
        keep += sorted((p for p in clips if p["p"] == pl), key=rank, reverse=True)[:cap]
    ims = dict(pool(thumb, keep, 10))
    keep = sorted((p for p in keep if p["p"] + p["id"] in ims), key=lambda p: -(p["views"] or 0))[:LIMIT_CLIPS]

    os.makedirs(f"{OUT}/data", exist_ok=True); os.makedirs(f"{OUT}/t", exist_ok=True)
    rows = []
    for p in keep:
        k = p["p"] + p["id"]
        if ims[k] is not None:
            ims[k].save(f"{OUT}/t/{k}.webp", quality=58, method=6)
        ti = re.sub(r"\s+", " ", re.sub(r"#[^\s#]+", "", p.get("title") or p["text"])).strip()
        tags = re.findall(r"#([^\s#]+)", p["text"])[:6]
        rows.append(dict(p=p["p"], id=p["id"], t=(ti or " ".join("#" + x for x in tags[:3]))[:110], by=p["by"], n=p["name"][:40], u=p["url"], v=p["views"], l=p["likes"],
                         s=p["len"], a=int(p["at"]) if p.get("at") else None, m=p["med"], o=p["out"], w=int(p.get("wide", False))))
    cnt = {k: sum(r["p"] == k for r in rows) for k in ("tt", "yt", "ig")}
    if cnt["tt"] < 100 or cnt["yt"] < 100 or cnt["ig"] < 10:
        sys.exit(f"TOO FEW CLIPS, nothing written: {cnt}")
    live = {r["p"] + r["id"] + ".webp" for r in rows}
    for f in os.listdir(f"{OUT}/t"):
        if f not in live:
            os.remove(f"{OUT}/t/{f}")
    with open(f"{OUT}/data/clips.json", "w") as f:
        f.write("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows) + "\n]\n")
    cnt = {k: sum(r["p"] == k for r in rows) for k in ("tt", "yt", "ig")}
    meta = dict(updated=datetime.now(timezone.utc).isoformat(timespec="seconds"), clips=cnt, pages={k: len({r["by"] for r in rows if r["p"] == k}) for k in cnt},
                scanned=dict(tiktok=len(users), youtube=len(chans), instagram=len(handles)), posts=sum(len(g) for g in allp), follow={"tt": CFG["tiktok"], "ig": CFG["instagram"], "yt": sorted({r["by"] for r in rows if r["p"] == "yt"})})
    json.dump(meta, open(f"{OUT}/data/meta.json", "w"), indent=1)

    # remember pages that keep posting fights
    def learn(key, groups, k, cap):
        new = [g[0][k] for g in sorted(groups, key=lambda g: -sum(p["fight"] for p in g)) if sum(p["fight"] for p in g) >= (2 if key == "instagram" else 5)]
        CFG[key] = list(dict.fromkeys(CFG[key] + new))[:cap]
    learn("tiktok", pages, "by", 110); learn("youtube", yp, "cid", 110); learn("instagram", ip, "by", 90)
    with open(sys.argv[1], "w") as f:
        f.write("{\n" + ",\n".join(f"{json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in CFG.items()) + "\n}\n")
    print(json.dumps({k: v for k, v in meta.items() if k != 'follow'}))


main()
