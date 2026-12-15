# -*- coding: utf-8 -*-
"""Live TV and radio: free channels and the user's own M3U playlist. Pure Python (no Kodi imports).

channel = {'id', 'name', 'group', 'logo', 'url', 'headers'}

CHANNELS and RADIO hold only free channels that the broadcasters stream openly themselves. Anything else
(e.g. the channels of the user's TV subscription) comes from the playlist in the settings.
"""
import hashlib
import re
import urllib.parse

from . import net

IMGUR = "https://i.imgur.com/"
NETERRA = "https://streamer103.neterra.tv/"
QSDN = "https://sdn-global-live-streaming-packager-cache.3qsdn.com/"

# (id, name, group, logo, url)
_FREE = [
    ("tv1", "TV1", "Общи", IMGUR + "YLDp5u3.png", "https://tv1.cloudcdn.bg/temp/livestream.m3u8"),
    ("kanal0", "Канал 0", "Общи", IMGUR + "mycxET5.jpg", "https://old.rn-tv.com/k0/stream.m3u8"),
    ("live7", "Live 7 TV", "Общи", IMGUR + "1VIWMNy.png",
     "https://cdn-eu-west-prod-ingest-infra-dacast-com.akamaized.net/"
     "df7ffb5d-c132-47c2-9bf4-3adaa96fdf5a/index.m3u8"),
    ("tvsb", "ТВ Справедлива България", "Общи", "https://tvsb.bg/theme/images/logo.png",
     "https://tv.tvsb.bg/112.m3u8"),
    ("zagora", "ТВ Загора", "Общи", IMGUR + "DvBboqe.png", "http://zagoratv.ddns.net:8080/tvzagora.m3u8"),
    ("shumen", "ТВ Шумен", "Общи", "", "http://109.104.223.124/hls/stream1.m3u8"),
    ("travel", "Travel TV", "Тематични", IMGUR + "5xllfed.png", NETERRA + "travel/live.m3u8"),
    ("thisisbg", "This is Bulgaria", "Тематични", IMGUR + "062jkXw.png", NETERRA + "thisisbulgaria/live.m3u8"),
    ("agro", "Агро ТВ", "Тематични", IMGUR + "tPMNDtD.png", "https://restr2.bgtv.bg/agro/hls/agro.m3u8"),
    ("codehealth", "Code Health", "Тематични", IMGUR + "NXBMzGV.png",
     "https://cdn2.invivo.bg/codehealth_test/index.m3u8"),
    ("codefashion", "Code Fashion", "Тематични", IMGUR + "mVc2g64.png",
     "https://cdn2.invivo.bg/Codefashion_5500/index.m3u8"),
    ("thevoice", "The Voice", "Музика", IMGUR + "OoJSmoj.png", "https://bss1.neterra.tv/thevoice/thevoice.m3u8"),
    ("magic", "Magic TV", "Музика", IMGUR + "n7bcrrp.png", "https://bss1.neterra.tv/magictv/magictv.m3u8"),
    ("city", "City TV", "Музика", IMGUR + "mFL452f.png", "https://tv.city.bg/play/tshls/citytv/index.m3u8"),
    ("dstv", "DSTV", "Музика", IMGUR + "YMgzzkf.png", "http://46.249.95.140:8081/hls/data.m3u8"),
    ("rmtv", "RMTV", "Музика", "https://rmtv.bg/img/logo.png",
     "https://transcoder1.bitcare.eu/streaming/rimextv/rmtv.m3u8"),
    ("tiankov", "Тянков Фолк", "Музика", IMGUR + "VKY4q64.png", NETERRA + "tiankov-folk/live.m3u8"),
    ("tiankov_orient", "Тянков Ориент Фолк", "Музика", IMGUR + "33LexyP.png", NETERRA + "tiankov-orient/live.m3u8"),
    ("deluxe", "Deluxe Music", "Музика", "", QSDN + "13456/13456_264_live.m3u8"),
    ("deluxe_dance", "Deluxe Dance", "Музика", "", QSDN + "64733/64733_264_live.m3u8"),
    ("deluxe_rap", "Deluxe Rap", "Музика", "", QSDN + "65183/65183_264_live.m3u8"),
    ("hope", "Hope Channel", "Религия", IMGUR + "bxzeEML.png",
     "https://hc1.hopetv.bg/live/hopetv_all.smil/playlist.m3u8"),
    ("light", "Light Channel", "Религия", IMGUR + "S3Fbf8T.png",
     "https://streamer1.streamhost.org/salive/GMIlcbgM/playlist.m3u8"),
    ("orthodox", "Пловдивска православна ТВ", "Религия", "",
     "http://78.130.149.196:1935/live/pptv.stream/playlist.m3u8"),
    ("dw", "DW (английски)", "Световни новини", IMGUR + "8MRNFb9.png",
     "https://dwamdstream102.akamaized.net/hls/live/2015525/dwstream102/index.m3u8"),
    ("france24", "France 24 (английски)", "Световни новини", "",
     "https://live.france24.com/hls/live/2037218/F24_EN_HI_HLS/master_5000.m3u8"),
    ("aljazeera", "Al Jazeera (английски)", "Световни новини", IMGUR + "7bRVpnu.png",
     "https://live-hls-apps-aje-fa.getaj.net/AJE/index.m3u8"),
    ("bloomberg", "Bloomberg TV Europe", "Световни новини", "",
     "https://www.bloomberg.com/media-manifest/streams/eu.m3u8"),
    ("cbsnews", "CBS News", "Световни новини", "",
     "https://cbsn-us.cbsnstream.cbsnews.com/out/v1/55a8648e8f134e82a470f83d562deeca/master.m3u8"),
    ("abcnews", "ABC News Live", "Световни новини", "",
     "https://abcnews-livestreams.akamaized.net/out/v1/42a9b78d0a1f4b6599bbdfb1ae512bc4/"
     "abcn-live-01-cmaf-manifest/abcn-live-01-index.m3u8"),
    ("trtworld", "TRT World", "Световни новини",
     "https://upload.wikimedia.org/wikipedia/commons/thumb/2/27/TRT_World.svg/960px-TRT_World.svg.png",
     "https://tv-trtworld.medya.trt.com.tr/master.m3u8"),
    ("africanews", "Africanews (английски)", "Световни новини", "",
     "https://cdn-euronews.akamaized.net/live/eds/africanews-en/25049/index.m3u8"),
    ("cgtn", "CGTN (английски)", "Световни новини",
     "https://upload.wikimedia.org/wikipedia/commons/thumb/8/81/CGTN.svg/960px-CGTN.svg.png",
     "https://english-livebkali.cgtn.com/live/encgtn.m3u8"),
    ("arirang", "Arirang (Корея, английски)", "Световни новини", IMGUR + "Asu5pE9.png",
     "https://amdlive-ch01-ctnd-com.akamaized.net/arirang_1ch/smil:arirang_1ch.smil/playlist.m3u8"),
    ("bloomberg_orig", "Bloomberg Originals", "Документални и спорт", "",
     "https://www.bloomberg.com/media-manifest/streams/qt.m3u8"),
    ("motorvision", "Motorvision+", "Документални и спорт", IMGUR + "5cs5GkJ.png",
     "https://r.eu.cdn-redge.media/livehls/oeu/mt/live/motorvision_en/live.livx/playlist.m3u8"),
    ("redbull", "Red Bull TV", "Документални и спорт", "",
     "https://3ea22335.wurl.com/master/f36d25e7e52f1ba8d7e56eb859c636563214f541/"
     "UmFrdXRlblRWLWdiX1JlZEJ1bGxUVl9ITFM/playlist.m3u8"),
]

_RADIO = [
    ("r_horizont", "БНР Хоризонт", "Новини и култура", "",
     "https://lb-hls.cdn.bg/2032/fls/Horizont.stream/playlist.m3u8"),
    ("r_botev", "БНР Христо Ботев", "Новини и култура", "",
     "https://lb-hls.cdn.bg/2032/fls/HrBotev.stream/playlist.m3u8"),
    ("r_bnr_sofia", "БНР Радио София", "Новини и култура", "",
     "https://lb-hls.cdn.bg/2032/fls/Sofia.stream/playlist.m3u8"),
    ("r_bnr_blagoevgrad", "БНР Радио Благоевград", "Новини и култура", "",
     "https://lb-hls.cdn.bg/2032/fls/Blagoevgrad.stream/playlist.m3u8"),
    ("r_bnr_vidin", "БНР Радио Видин", "Новини и култура", "",
     "https://lb-hls.cdn.bg/2032/fls/Vidin.stream/playlist.m3u8"),
    ("r_bnr_burgas", "БНР Радио Бургас", "Новини и култура", "", "http://stream.bnr.bg:8037/radio-burgas.aac"),
    ("r_bnr_kardzhali", "БНР Радио Кърджали", "Новини и култура", "",
     "http://stream.bnr.bg:8038/radio-kardzhali.aac"),
    ("r_darik", "Дарик радио", "Новини и култура", "https://darik.bg/assets/images/apple.png",
     "https://a12.asurahosting.com/listen/darik_radio/radio.mp3"),
    ("r_focus", "Радио Фокус", "Новини и култура", "", "https://focusradio.dataserv.cc/1"),
    ("r_novanews", "Nova News", "Новини и култура", "", "https://play.global.audio/novanewshi.aac"),
    ("r_bgradio", "БГ Радио", "Българска музика", "https://bgradio.bg/theme_assets/bgradio/images/favicon.png",
     "https://play.global.audio/bgradio128"),
    ("r_bgestrada", "BG Estrada", "Българска музика", "https://www.radioplay.bg/assets/logos/bgestrada.png",
     "https://play.global.audio/bgestradahi.aac"),
    ("r_binar_pop", "БНР Бинар: БГ поп", "Българска музика", "",
     "https://lb-hls.cdn.bg/2003/fls/BINAR-BgPop.stream/playlist.m3u8"),
    ("r_radio1", "Радио 1", "Хитове", "", "http://stream.metacast.eu/radio1128"),
    ("r_energy", "Radio Energy (NRJ)", "Хитове", "https://media.metacast.eu/pictures/10_2015/OdriLYWpbHJqKDAcGCMv-7384.png",
     "http://play.global.audio/nrj128"),
    ("r_city", "Radio City", "Хитове", "https://www.radioplay.bg/assets/logos/radiocity.png",
     "https://play.global.audio/cityhi.aac"),
    ("r_thevoice", "Radio The Voice", "Хитове", "", "https://bss1.neterra.tv/thevoicefm/thevoicefm.m3u8"),
    ("r_magicfm", "Magic FM", "Хитове", "https://www.magic.bg/resources/assets/images/favicon/apple-touch-icon.png",
     "https://nova-radio.neterra.tv/magicfm"),
    ("r_vitosha", "Радио Витоша", "Хитове", "", "https://bss1.neterra.tv/vitosha/vitosha.m3u8"),
    ("r_njoy", "N-JOY", "Хитове", "", "https://cdn.bweb.bg/radio/njoy.mp3"),
    ("r_btvradio", "bTV Radio", "Хитове", "", "https://cdn.bweb.bg/radio/btv-radio.mp3"),
    ("r_novaradio", "Радио Nova", "Хитове", "", "https://25453.live.streamtheworld.com/RADIO_NOVAAAC_H.aac"),
    ("r_fresh", "Radio Fresh!", "Хитове", "https://radiofresh.bg/i/logo.png",
     "https://streamer2.atlantis.bg:8443/fresh"),
    ("r_fmplus", "FM+", "Хитове", "https://radiofmplus.bg/i/logo.png", "https://pulsar.atlantis.bg:8443/fmplusnew"),
    ("r_avtoradio", "Авторадио", "Хитове", "https://avtoradio.bg/ar_logo.f88b409f.png",
     "https://playerservices.streamtheworld.com/api/livestream-redirect/AVTORADIOAAC_H.aac"),
    ("r_dolcevita", "Dolce Vita", "Хитове", "https://radiodolcevita.bg/i/dolcevita.png",
     "https://streamer2.atlantis.bg:8443/dolcevita"),
    ("r_maxxfm", "Maxx FM", "Хитове", "https://radiomaxxfm.com/wp-content/uploads/2021/09/maxxfmlogo.png",
     "https://play.radiomaxxfm.com/maxx-high"),
    ("r_melody", "Радио Мелъди", "Хитове", "https://radiomelody.bg/i/logo.png", "http://193.108.24.6:8000/melody"),
    ("r_energy90", "Energy 90s", "Хитове", "", "https://play.global.audio/energy-90shi.aac"),
    ("r_radio1rock", "Радио 1 Рок", "Рок", "https://www.radio1rock.bg/theme_assets/radio1rock/images/logo.png",
     "http://play.global.audio/radio1rockhi.aac"),
    ("r_zrock", "Z-Rock", "Рок", "http://zrockradio.bg/wp-content/uploads/2017/08/zrock_logo.png",
     "http://193.108.24.6:8000/zrock"),
    ("r_tangra", "Тангра Мега Рок", "Рок", "", "http://stream-bg-01.radiotangra.com:8000/Tangra-high"),
    ("r_badrock", "BadRock", "Рок", "https://badrockradio.net/wp-content/themes/proradio-child/img/badrock_app_icon.jpg",
     "https://streams.badrockradio.net/national"),
    ("r_jazzfm", "Jazz FM", "Джаз, класика, чилаут", "https://jazzfm.bg/static/bg/microsites/jazzfm/img/logo.png",
     "https://cdn.bweb.bg/radio/jazz-fm.mp3"),
    ("r_classicfm", "Classic FM", "Джаз, класика, чилаут", "https://classicfm.bg/static/bg/microsites/classicfm/img/logo_header.png",
     "https://cdn.bweb.bg/radio/classic-fm.mp3"),
    ("r_vanilla", "Vanilla", "Джаз, класика, чилаут", "https://www.radioplay.bg/assets/logos/vanilla.png",
     "https://play.global.audio/vanillahi.aac"),
    ("r_cafe", "Radioplay Cafe", "Джаз, класика, чилаут", "https://www.radioplay.bg/assets/logos/cafe.png",
     "https://play.global.audio/cafehi.aac"),
    ("r_veselina", "Радио Веселина", "Фолк и фолклор", "https://www.radioveselina.bg/resources/assets/images/favicon/apple-touch-icon.png",
     "https://bss1.neterra.tv/veselina/veselina.m3u8"),
    ("r_veronika", "Радио Вероника", "Фолк и фолклор", "https://www.radioplay.bg/assets/logos/radioveronika.png",
     "http://play.global.audio/veronikahi.aac"),
    ("r_veselinafolk", "Веселина Фолк", "Фолк и фолклор", "", "https://nova-radio.neterra.tv/veselinafolk"),
    ("r_ultra", "Радио Ultra", "Фолк и фолклор", "", "http://88.80.96.25:40070/ultra.mp3"),
    ("r_horo", "Радио Хоро", "Фолк и фолклор", "", "http://g5.turbohost.eu:8020/stream256"),
]


def _channels(rows):
    return [{"id": c[0], "name": c[1], "group": c[2], "logo": c[3], "url": c[4], "headers": {}} for c in rows]


CHANNELS = _channels(_FREE)
RADIO = _channels(_RADIO)

NO_GROUP = "Други"
MAX_PLAYLIST = 30 * 1024 * 1024
ATTR = re.compile(r'([\w-]+)="([^"]*)"')
HEADER_NAMES = {"user-agent": "User-Agent", "http-user-agent": "User-Agent",
                "referer": "Referer", "referrer": "Referer", "http-referrer": "Referer",
                "http-referer": "Referer", "origin": "Origin", "http-origin": "Origin"}


def parse_m3u(text):
    """Channels of an extended M3U playlist, in its order."""
    out, name, attrs, headers, group = [], "", {}, {}, ""
    for line in text.lstrip("\ufeff").splitlines():
        line = line.strip()
        if not line:
            continue
        if line.upper().startswith("#EXTINF"):
            attrs = {k.lower(): v for k, v in ATTR.findall(line)}
            # the name follows the comma after the last attribute; looking for the last '",' also
            # copes with lists whose attributes were cut in the middle by a careless converter
            name = line.rpartition('",')[2] if '",' in line else line.partition(",")[2]
            name = name.strip() or attrs.get("tvg-name", "")
            headers = {HEADER_NAMES[k]: v for k, v in attrs.items() if k in HEADER_NAMES and v}
            group = attrs.get("group-title", "")
        elif line.upper().startswith("#EXTGRP:"):
            group = group or line[8:].strip()
        elif line.upper().startswith("#EXTVLCOPT:"):
            key, _, value = line[11:].partition("=")
            key = HEADER_NAMES.get(key.strip().lower())
            if key and value.strip():
                headers[key] = value.strip()
        elif not line.startswith("#"):
            url, _, tail = line.partition("|")  # Kodi style: url|User-Agent=...&Referer=...
            for part in tail.split("&"):
                key, _, value = part.partition("=")
                key = HEADER_NAMES.get(key.strip().lower())
                if key and value:
                    headers[key] = urllib.parse.unquote(value)
            if re.match(r"(?i)(https?|rtmps?|rtsp|udp|rtp|mms)://", url):
                title = name or url
                out.append({
                    # by name: the addresses in a playlist often carry a token that changes
                    "id": "m" + hashlib.sha1(title.lower().encode("utf-8")).hexdigest()[:14],
                    "name": title, "group": group.split(";")[0].strip() or NO_GROUP,
                    "logo": attrs.get("tvg-logo", ""), "url": url, "headers": headers,
                })
            name, attrs, headers, group = "", {}, {}, ""
    return out


def load_playlist(url, timeout=25):
    """Download and parse a playlist. Only http(s): the address comes from the user's settings."""
    url = (url or "").strip()
    if not re.match(r"(?i)https?://", url):
        raise ValueError("адресът на M3U списъка трябва да започва с http:// или https://")
    with net.open_url(url, timeout=timeout) as resp:
        data = resp.read(MAX_PLAYLIST + 1)
    if len(data) > MAX_PLAYLIST:
        raise ValueError("M3U списъкът е твърде голям")
    return parse_m3u(data.decode("utf-8", "replace"))


def groups(channels):
    """Group names in the order of the list, without repeats."""
    return list(dict.fromkeys(c["group"] for c in channels))
