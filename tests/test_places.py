import json
import sqlite3
from pathlib import Path

import pytest

from pipeline.places import Place, classify, fts_query, place_from_tags, write_places_db

FIXTURE = Path(__file__).parent / "fixtures" / "mini.osm"
SHANGHAI_BBOX = (120.85, 30.67, 122.00, 31.88)


def test_classify():
    assert classify({"amenity": "restaurant"}) == "eat"
    assert classify({"tourism": "museum"}) == "see"
    assert classify({"historic": "temple"}) == "see"
    assert classify({"leisure": "park"}) == "see"
    assert classify({"tourism": "hotel"}) == "stay"
    assert classify({"shop": "bakery"}) is None


def test_place_from_tags_prefers_zh_hans_and_builds_address():
    p = place_from_tags(
        "n1",
        {"amenity": "cafe", "name": "Blue Cafe", "name:zh": "蓝咖啡", "name:zh-Hans": "蓝色咖啡",
         "addr:city": "上海市", "addr:street": "南京路", "addr:housenumber": "1"},
        31.2, 121.4, pinyin=lambda s: "py",
    )
    assert p.name_zh == "蓝色咖啡"
    assert p.address_zh == "上海市 南京路 1"
    assert p.kind == "eat"
    assert json.loads(p.tags_json)["amenity"] == "cafe"


def test_place_from_tags_skips_unnamed_and_unclassified():
    assert place_from_tags("n3", {"amenity": "restaurant"}, 31.2, 121.4, pinyin=str) is None
    assert place_from_tags("n4", {"shop": "bakery", "name": "面包"}, 31.2, 121.4, pinyin=str) is None


def test_pinyin():
    pypinyin = pytest.importorskip("pypinyin")
    from pipeline.places import to_pinyin
    assert to_pinyin("外滩") == "wài tān"


def test_extract_from_fixture():
    pytest.importorskip("osmium")
    pytest.importorskip("pypinyin")
    from pipeline.places import extract_places
    places = extract_places(FIXTURE, SHANGHAI_BBOX)
    names = sorted(p.name_zh for p in places)
    assert names == ["上海博物馆", "南翔馒头店", "和平饭店"]
    museum = next(p for p in places if p.name_zh == "上海博物馆")
    assert museum.osm_id == "w100" and museum.kind == "see"
    assert 31.2 < museum.lat < 31.21 and 121.4 < museum.lon < 121.41


def _place(osm_id, name_zh, pinyin, kind="see", name_en=None):
    return Place(osm_id, kind, name_zh, name_en, pinyin, 31.24, 121.49, None, "{}")


def test_fts_search(tmp_path):
    db = tmp_path / "places.sqlite"
    n = write_places_db([_place("n1", "外滩", "wài tān", name_en="The Bund"),
                         _place("n2", "豫园", "yù yuán")], db)
    assert n == 2
    con = sqlite3.connect(db)
    def search(text):
        rows = con.execute(
            "SELECT p.name_zh FROM places_fts f JOIN places p ON p.id = f.rowid WHERE places_fts MATCH ?",
            (fts_query(text),)).fetchall()
        return [r[0] for r in rows]
    assert search("外滩") == ["外滩"]
    assert search("wai") == ["外滩"]
    assert search("bund") == ["外滩"]
    assert search("豫") == ["豫园"]
    assert con.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone() == ("2",)


def test_classify_wider_categories():
    assert classify({"railway": "station"}) == "transit"
    assert classify({"station": "subway", "public_transport": "station"}) == "transit"
    assert classify({"amenity": "bus_station"}) == "transit"
    assert classify({"aeroway": "aerodrome"}) == "transit"
    assert classify({"shop": "mall"}) == "shop"
    assert classify({"shop": "supermarket"}) == "shop"
    assert classify({"shop": "convenience"}) == "shop"
    assert classify({"amenity": "marketplace"}) == "shop"
    assert classify({"amenity": "hospital"}) == "service"
    assert classify({"amenity": "pharmacy"}) == "service"
    assert classify({"amenity": "toilets"}) == "service"
    assert classify({"amenity": "atm"}) == "service"
    assert classify({"railway": "subway_entrance"}) is None
    assert classify({"shop": "bakery"}) is None


def test_unnamed_toilets_and_atm_get_default_name():
    t = place_from_tags("n7", {"amenity": "toilets"}, 31.2, 121.4, pinyin=lambda s: "py")
    a = place_from_tags("n8", {"amenity": "atm", "operator": "中国银行"}, 31.2, 121.4, pinyin=lambda s: "py")
    assert t is not None and t.name_zh == "公共厕所" and t.kind == "service"
    assert a is not None and a.name_zh == "中国银行 ATM"
    assert place_from_tags("n9", {"amenity": "hospital"}, 31.2, 121.4, pinyin=str) is None


def test_extract_multipolygon_relation():
    pytest.importorskip("osmium")
    pytest.importorskip("pypinyin")
    from pipeline.places import extract_places
    places = extract_places(Path(__file__).parent / "fixtures" / "mini_area.osm", (121.0, 31.0, 122.0, 32.0))
    assert [(p.osm_id, p.name_zh, p.kind) for p in places] == [("r300", "来福士广场", "shop")]
    assert 31.23 < places[0].lat < 31.24 and 121.47 < places[0].lon < 121.48


def test_places_of_worship_are_sights():
    # 寒山寺, 净慈寺, 玄妙观 chỉ có amenity=place_of_worship trên OSM.
    assert classify({"amenity": "place_of_worship", "religion": "buddhist"}) == "see"
    assert classify({"amenity": "place_of_worship", "religion": "taoist"}) == "see"


def test_named_pedestrian_streets_are_sights_once_per_name():
    # 平江路, 白堤: phố đi bộ / đê đi bộ nổi tiếng, trên OSM chỉ là highway=pedestrian, chia nhiều đoạn.
    from pipeline.places import dedupe_streets
    assert classify({"highway": "pedestrian"}) == "see"
    assert classify({"highway": "residential"}) is None
    a = Place("w1", "see", "平江路", None, "", 31.31, 120.63, None, '{"highway": "pedestrian"}')
    b = Place("w2", "see", "平江路", None, "", 31.32, 120.63, None, '{"highway": "pedestrian"}')
    c = Place("n3", "see", "平江路", None, "", 31.31, 120.63, None, '{"tourism": "attraction"}')
    d = Place("w4", "see", "白堤", None, "", 30.26, 120.15, None, '{"highway": "pedestrian"}')
    assert [p.osm_id for p in dedupe_streets([a, b, c, d])] == ["w1", "n3", "w4"]


def test_famous_lakes_and_scenic_areas_are_places():
    # 西湖 chỉ là mặt nước (natural=water) trong OSM: trước đây không vào gói nên gõ "Tây Hồ" không ra chính hồ.
    lake = {"natural": "water", "water": "lake", "name": "西湖", "wikidata": "Q19719"}
    assert classify(lake) == "see"
    scenic = {"boundary": "protected_area", "name": "西湖风景名胜区", "wikidata": "Q1074"}
    assert classify(scenic) == "see"
    # Ao hồ vô danh / không nổi tiếng (không có wikidata) thì bỏ, để gói nhẹ.
    assert classify({"natural": "water", "name": "小池塘"}) is None
    assert classify({"boundary": "protected_area", "name": "某保护区"}) is None


def test_more_everyday_categories():
    # Rạp chiếu phim / nhà hát, hiệu sách, cửa hàng điện thoại (mua SIM), massage, đổi tiền, thuỷ cung.
    assert classify({"amenity": "cinema", "name": "影城"}) == "see"
    assert classify({"amenity": "theatre", "name": "大剧院"}) == "see"
    assert classify({"tourism": "aquarium", "name": "海洋水族馆"}) == "see"
    assert classify({"shop": "books", "name": "书店"}) == "shop"
    assert classify({"shop": "mobile_phone", "name": "中国移动"}) == "shop"
    assert classify({"shop": "massage", "name": "足浴"}) == "shop"
    assert classify({"amenity": "bureau_de_change"}) == "service"
