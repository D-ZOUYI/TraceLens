"""Classify a session's source separately from the visitor's country."""
import re
from urllib.parse import urlsplit


# name, default channel, platform market, known aliases / referrer domains
PLATFORMS = (
    ("google", "seo", "overseas", "google.com"),
    ("bing", "seo", "overseas", "bing.com"),
    ("baidu", "seo", "domestic", "baidu.com"),
    ("sogou", "seo", "domestic", "sogou.com"),
    ("360", "seo", "domestic", "so.com 360.cn"),
    ("shenma", "seo", "domestic", "sm.cn"),
    ("duckduckgo", "seo", "overseas", "duckduckgo.com"),
    ("yahoo", "seo", "overseas", "yahoo.com yahoo.co.jp"),
    ("yandex", "seo", "overseas", "yandex.ru yandex.com"),
    ("brave-search", "seo", "overseas", "search.brave.com"),
    ("naver", "seo", "overseas", "search.naver.com"),
    ("other-search", "seo", "unknown", ""),
    ("kimi", "geo", "domestic", "kimi.com kimi.moonshot.cn kimichat.com"),
    ("deepseek", "geo", "domestic", "deepseek.com"),
    ("doubao", "geo", "domestic", "doubao.com"),
    ("qwen", "geo", "domestic", "qwen.ai tongyi.com tongyi.aliyun.com"),
    ("yuanbao", "geo", "domestic", "yuanbao.tencent.com yuanbao.com"),
    ("chatgpt", "geo", "overseas", "chatgpt.com chat.openai.com openai-chatgpt"),
    ("claude", "geo", "overseas", "claude.ai claude.com"),
    ("perplexity", "geo", "overseas", "perplexity.ai"),
    ("gemini", "geo", "overseas", "gemini.google.com bard.google.com"),
    ("copilot", "geo", "overseas", "copilot.microsoft.com"),
    ("grok", "geo", "overseas", "grok.com"),
    ("qq-mail", "email", "domestic", "mail.qq.com wx.mail.qq.com qqmail"),
    ("netease-mail", "email", "domestic", "mail.163.com mail.126.com mail.yeah.net"),
    ("gmail", "email", "overseas", "mail.google.com gmail.com"),
    ("outlook", "email", "overseas", "outlook.com outlook.live.com outlook.office.com outlook.office365.com"),
    ("yahoo-mail", "email", "overseas", "mail.yahoo.com mail.yahoo.co.jp"),
    ("wechat", "social", "domestic", "weixin.qq.com wechat.com weixin wechat-article"),
    ("xiaohongshu", "social", "domestic", "xiaohongshu.com xhslink.com rednote"),
    ("zhihu", "social", "domestic", "zhihu.com"),
    ("bilibili", "social", "domestic", "bilibili.com b23.tv"),
    ("douyin", "social", "domestic", "douyin.com"),
    ("weibo", "social", "domestic", "weibo.com weibo.cn"),
    ("juejin", "referral", "domestic", "juejin.cn link.juejin.cn xitu.io"),
    ("csdn", "referral", "domestic", "csdn.net"),
    ("x", "social", "overseas", "x.com twitter.com twitter t.co"),
    ("reddit", "social", "overseas", "reddit.com redd.it"),
    ("linkedin", "social", "overseas", "linkedin.com lnkd.in"),
    ("facebook", "social", "overseas", "facebook.com fb.com"),
    ("instagram", "social", "overseas", "instagram.com"),
    ("youtube", "social", "overseas", "youtube.com youtu.be"),
    ("tiktok", "social", "overseas", "tiktok.com"),
    ("github", "referral", "overseas", "github.com github.io"),
    ("producthunt", "referral", "overseas", "producthunt.com product-hunt"),
    ("hacker-news", "referral", "overseas", "news.ycombinator.com hackernews hn"),
    ("stackoverflow", "referral", "overseas", "stackoverflow.com stackexchange.com"),
    ("medium", "referral", "overseas", "medium.com"),
)
ALIASES = {alias: (name, kind, region) for name, kind, region, domains in PLATFORMS
           for alias in (name, *domains.split())}
GOOGLE_DOMAIN = re.compile(r"google\.(?:com|[a-z]{2}|co\.[a-z]{2}|com\.[a-z]{2})$")
OVERSEAS_SITE_SUFFIXES = set("au ca de fr hk id in jp kr my nl nz sg tw uk us vn".split())
COUNTRY_CODES = set("""
AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ
CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR
GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP
KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT
MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW
SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG
UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW
""".split())


def _normalized_source(source):
    source = (source or "").strip().lower().rstrip(".")
    if "://" in source:
        try:
            source = urlsplit(source).hostname or source
        except ValueError:
            pass
    return source.removeprefix("www.")


def _platform(source):
    host = source
    while host:
        if GOOGLE_DOMAIN.fullmatch(host):
            return ALIASES["google"] if host == source else (source, "referral", "overseas")
        if host in ALIASES and (host == source or "." in host):
            return ALIASES[host]
        host = host.partition(".")[2]
    label, separator, suffix = source.rpartition(".")
    if not separator or not label:
        return source, "other", "unknown"
    region = "domestic" if suffix == "cn" else "overseas" if suffix in OVERSEAS_SITE_SUFFIXES else "unknown"
    return source, "referral", region


def classify(source, medium):
    source = _normalized_source(source)
    medium = (medium or "").strip().lower()
    if source in ("", "(direct)", "direct", "(none)"):
        if medium in ("", "(none)", "none", "direct"):
            return "direct", "direct", "unknown"
        source = ""
    name, kind, region = _platform(source)
    if medium in ("email", "e-mail", "newsletter", "mail"):
        return name or "email", "email", region
    if medium in ("cpc", "ppc", "cpm", "cpa", "paid", "paid_search", "paid-search", "paid_social", "paid-social", "display", "ads"):
        kind = "paid"
    elif medium in ("geo", "ai", "llm", "ai_referral", "ai-referral", "ai-search"):
        kind = "geo"
    elif kind in ("other", "referral"):
        kind = {"organic": "seo", "seo": "seo", "social": "social", "referral": "referral"}.get(medium, kind)
    return name or "unknown", kind, region


def visitor_region(region):
    country = re.split(r"[-_]", (region or "").strip().upper(), maxsplit=1)[0]
    if country in COUNTRY_CODES:
        return country, "domestic" if country == "CN" else "overseas"
    return "", "unknown"
