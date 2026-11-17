"""提醒读侧聚合（跨事件去重）纯函数测试。"""

from datetime import UTC, datetime, timedelta

from app.risks.grouping import (
    AlertGroupMember,
    event_region_keys,
    event_time_window,
    group_alert_members,
    location_region_key,
    region_keys_overlap,
    representative,
    should_merge,
    should_merge_event,
)

BASE = datetime(2026, 10, 22, 0, tzinfo=UTC)


def _member(
    alert_id: int,
    *,
    supplier_id: int = 1,
    event_type: str = "weather",
    level: str = "P3",
    start: datetime | None = None,
    end: datetime | None = None,
    regions: frozenset[str] = frozenset({"region:浙江"}),
) -> AlertGroupMember:
    return AlertGroupMember(
        alert_id=alert_id,
        supplier_id=supplier_id,
        event_type=event_type,
        event_id=alert_id,
        level=level,
        score=60,
        updated_at=BASE,
        start_at=start or BASE,
        end_at=end or BASE + timedelta(days=3),
        region_keys=regions,
    )


class TestRegionKey:
    def test_district_preferred_with_hierarchy_prefix(self) -> None:
        key = location_region_key(region="江苏省", city="苏州市", district="昆山市")
        assert key == "district:江苏省:苏州市:昆山市"

    def test_city_falls_back_when_no_district(self) -> None:
        assert location_region_key(region="江苏省", city="苏州市", district=None) == (
            "city:江苏省:苏州市"
        )

    def test_province_only_for_announcements(self) -> None:
        assert location_region_key(region="浙江省", city=None, district=None) == (
            "region:浙江省"
        )

    def test_same_name_province_and_district_do_not_collide(self) -> None:
        """河北省与天津市河北区必须得到不同键，避免跨省误并。"""
        province = location_region_key(region="河北省", city=None, district=None)
        district = location_region_key(region="天津市", city="天津市", district="河北区")
        assert province != district

    def test_no_location_yields_empty_keys(self) -> None:
        assert location_region_key(region=None, city=None, district=None) is None
        assert event_region_keys([]) == frozenset()


class TestEventWindow:
    def test_prefers_event_times(self) -> None:
        window = event_time_window(
            start_at=BASE,
            end_at=BASE + timedelta(days=2),
            valid_until=BASE + timedelta(days=5),
            created_at=BASE,
            updated_at=BASE,
        )
        assert window == (BASE, BASE + timedelta(days=2))

    def test_falls_back_to_valid_until(self) -> None:
        window = event_time_window(
            start_at=None,
            end_at=None,
            valid_until=BASE + timedelta(days=3),
            created_at=BASE,
            updated_at=BASE,
        )
        assert window == (BASE, BASE + timedelta(days=3))

    def test_naive_datetime_is_rejected(self) -> None:
        assert (
            event_time_window(
                start_at=datetime(2026, 10, 22),
                end_at=None,
                valid_until=None,
                created_at=None,
                updated_at=None,
            )
            is None
        )


class TestShouldMerge:
    def test_same_supplier_region_overlap_and_type_merges(self) -> None:
        assert should_merge(_member(1), _member(2)) is True

    def test_different_supplier_does_not_merge(self) -> None:
        assert should_merge(_member(1), _member(2, supplier_id=2)) is False

    def test_different_event_type_does_not_merge(self) -> None:
        assert should_merge(_member(1), _member(2, event_type="geological")) is False

    def test_non_overlapping_time_does_not_merge(self) -> None:
        left = _member(1, start=BASE, end=BASE + timedelta(days=1))
        right = _member(
            2, start=BASE + timedelta(days=5), end=BASE + timedelta(days=6)
        )
        assert should_merge(left, right) is False

    def test_disjoint_region_does_not_merge(self) -> None:
        left = _member(1, regions=frozenset({"region:浙江"}))
        right = _member(2, regions=frozenset({"region:江苏"}))
        assert should_merge(left, right) is False

    def test_shared_region_among_multiple_merges(self) -> None:
        """公告一稿多省时，只要有一个区域交集即可合并。"""
        left = _member(1, regions=frozenset({"region:浙江", "region:江苏"}))
        right = _member(2, regions=frozenset({"region:江苏", "region:上海"}))
        assert should_merge(left, right) is True

    def test_missing_region_never_merges(self) -> None:
        left = _member(1, regions=frozenset())
        right = _member(2)
        assert should_merge(left, right) is False

    def test_province_wide_and_local_weather_merge(self) -> None:
        """全国性公告（仅省级）与地方事件属于同一区域语义。"""
        left = _member(1, regions=frozenset({"region:山东省"}))
        right = _member(2, regions=frozenset({"city:山东省:潍坊市"}))
        assert should_merge(left, right) is True

    def test_hierarchy_overlap_does_not_cross_event_type(self) -> None:
        left = _member(1, regions=frozenset({"region:山东省"}))
        right = _member(
            2,
            event_type="geological",
            regions=frozenset({"district:山东省:潍坊市:青州市"}),
        )
        assert should_merge(left, right) is False


class TestRegionKeysOverlap:
    """地区判断改为层级包含：省级键覆盖同省下级键，不再要求键完全相同。"""

    def test_province_covers_city(self) -> None:
        province = frozenset({"region:山东省"})
        city = frozenset({"city:山东省:潍坊市"})
        assert region_keys_overlap(province, city) is True
        assert region_keys_overlap(city, province) is True

    def test_province_covers_district(self) -> None:
        assert (
            region_keys_overlap(
                frozenset({"region:山东省"}),
                frozenset({"district:山东省:潍坊市:青州市"}),
            )
            is True
        )

    def test_city_covers_its_districts(self) -> None:
        city = frozenset({"city:山东省:潍坊市"})
        district = frozenset({"district:山东省:潍坊市:青州市"})
        assert region_keys_overlap(city, district) is True
        assert region_keys_overlap(district, city) is True

    def test_municipality_city_without_province_matches_district(self) -> None:
        """city::天津市（省级为空）只按城市名比较，兼容直辖市的两种写法。"""
        assert (
            region_keys_overlap(
                frozenset({"city::天津市"}),
                frozenset({"district:天津市:天津市:静海区"}),
            )
            is True
        )

    def test_identical_keys_overlap(self) -> None:
        keys = frozenset({"district:山东省:潍坊市:青州市"})
        assert region_keys_overlap(keys, keys) is True

    def test_different_provinces_do_not_overlap(self) -> None:
        assert (
            region_keys_overlap(
                frozenset({"region:山东省"}),
                frozenset({"city:江苏省:苏州市"}),
            )
            is False
        )

    def test_same_province_different_cities_do_not_overlap(self) -> None:
        assert (
            region_keys_overlap(
                frozenset({"city:山东省:潍坊市"}),
                frozenset({"city:山东省:济南市"}),
            )
            is False
        )
        assert (
            region_keys_overlap(
                frozenset({"district:山东省:潍坊市:青州市"}),
                frozenset({"district:山东省:济南市:历下区"}),
            )
            is False
        )

    def test_empty_set_never_overlaps(self) -> None:
        assert region_keys_overlap(frozenset(), frozenset({"region:山东省"})) is False
        assert region_keys_overlap(frozenset({"region:山东省"}), frozenset()) is False
        assert region_keys_overlap(frozenset(), frozenset()) is False

    def test_invalid_keys_do_not_overlap(self) -> None:
        invalid = frozenset({"bogus:山东省"})
        assert region_keys_overlap(invalid, invalid) is False
        assert region_keys_overlap(invalid, frozenset({"region:山东省"})) is False


class TestEventLevelMerge:
    """事件级聚类：同类型 + 地点键完全相同 + 时间窗重叠；不做层级桥接。"""

    WINDOW = (BASE, BASE + timedelta(days=3))

    def test_same_type_and_same_region_key_merges(self) -> None:
        assert (
            should_merge_event(
                left_event_type="weather",
                left_region_keys=frozenset({"region:浙江"}),
                left_window=self.WINDOW,
                right_event_type="weather",
                right_region_keys=frozenset({"region:浙江"}),
                right_window=(BASE + timedelta(days=1), BASE + timedelta(days=4)),
            )
            is True
        )

    def test_different_type_never_merges(self) -> None:
        assert (
            should_merge_event(
                left_event_type="weather",
                left_region_keys=frozenset({"region:浙江"}),
                left_window=self.WINDOW,
                right_event_type="geological",
                right_region_keys=frozenset({"region:浙江"}),
                right_window=self.WINDOW,
            )
            is False
        )

    def test_missing_region_never_merges(self) -> None:
        assert (
            should_merge_event(
                left_event_type="weather",
                left_region_keys=frozenset(),
                left_window=self.WINDOW,
                right_event_type="weather",
                right_region_keys=frozenset({"region:浙江"}),
                right_window=self.WINDOW,
            )
            is False
        )

    def test_missing_window_never_merges(self) -> None:
        assert (
            should_merge_event(
                left_event_type="weather",
                left_region_keys=frozenset({"region:浙江"}),
                left_window=None,
                right_event_type="weather",
                right_region_keys=frozenset({"region:浙江"}),
                right_window=self.WINDOW,
            )
            is False
        )

    def test_non_overlapping_window_never_merges(self) -> None:
        assert (
            should_merge_event(
                left_event_type="weather",
                left_region_keys=frozenset({"region:浙江"}),
                left_window=(BASE, BASE + timedelta(days=1)),
                right_event_type="weather",
                right_region_keys=frozenset({"region:浙江"}),
                right_window=(BASE + timedelta(days=5), BASE + timedelta(days=6)),
            )
            is False
        )

    def test_shared_region_key_among_several_merges(self) -> None:
        assert (
            should_merge_event(
                left_event_type="weather",
                left_region_keys=frozenset({"region:浙江", "region:江苏"}),
                left_window=self.WINDOW,
                right_event_type="weather",
                right_region_keys=frozenset({"region:江苏", "region:上海"}),
                right_window=self.WINDOW,
            )
            is True
        )

    def test_province_wide_and_local_events_do_not_merge(self) -> None:
        """省级公告与地方事件是不同地点，事件簇要求精确地点，各自成组。"""
        assert (
            should_merge_event(
                left_event_type="weather",
                left_region_keys=frozenset({"region:山东省"}),
                left_window=self.WINDOW,
                right_event_type="weather",
                right_region_keys=frozenset({"district:山东省:潍坊市:青州市"}),
                right_window=self.WINDOW,
            )
            is False
        )
        # 市级与同市下辖区县同样不合并（层级包含只在供应商组生效）。
        assert (
            should_merge_event(
                left_event_type="weather",
                left_region_keys=frozenset({"city:山东省:潍坊市"}),
                left_window=self.WINDOW,
                right_event_type="weather",
                right_region_keys=frozenset({"district:山东省:潍坊市:青州市"}),
                right_window=self.WINDOW,
            )
            is False
        )

    def test_different_province_or_city_do_not_merge(self) -> None:
        assert (
            should_merge_event(
                left_event_type="weather",
                left_region_keys=frozenset({"region:山东省"}),
                left_window=self.WINDOW,
                right_event_type="weather",
                right_region_keys=frozenset({"region:江苏省"}),
                right_window=self.WINDOW,
            )
            is False
        )
        assert (
            should_merge_event(
                left_event_type="weather",
                left_region_keys=frozenset({"city:山东省:潍坊市"}),
                left_window=self.WINDOW,
                right_event_type="weather",
                right_region_keys=frozenset({"city:山东省:济南市"}),
                right_window=self.WINDOW,
            )
            is False
        )


class TestGrouping:
    def test_transitive_group_of_three(self) -> None:
        groups = group_alert_members([_member(1), _member(2), _member(3)])
        assert len(groups) == 1
        assert {member.alert_id for member in groups[0]} == {1, 2, 3}

    def test_separate_suppliers_and_types(self) -> None:
        groups = group_alert_members(
            [
                _member(1),
                _member(2),
                _member(3, supplier_id=2),
                _member(4, event_type="geological"),
            ]
        )
        assert len(groups) == 3

    def test_national_and_local_weather_events_form_one_group(self) -> None:
        """同供应商的全国性与地方性天气事件层级相交，合并为一组；跨类型仍分开。"""
        groups = group_alert_members(
            [
                _member(1, regions=frozenset({"region:山东省"})),
                _member(2, regions=frozenset({"city:山东省:潍坊市"})),
                _member(
                    3, regions=frozenset({"district:山东省:潍坊市:青州市"})
                ),
                _member(
                    4,
                    event_type="geological",
                    regions=frozenset({"region:山东省"}),
                ),
            ]
        )
        assert len(groups) == 2
        weather_group = next(
            group for group in groups if group[0].event_type == "weather"
        )
        assert {member.alert_id for member in weather_group} == {1, 2, 3}
        geological_group = next(
            group for group in groups if group[0].event_type == "geological"
        )
        assert [member.alert_id for member in geological_group] == [4]

    def test_representative_prefers_higher_level(self) -> None:
        group = [
            _member(1, level="P3"),
            _member(2, level="P1"),
            _member(3, level="P2"),
        ]
        assert representative(group).alert_id == 2

    def test_representative_same_level_prefers_latest(self) -> None:
        older = _member(1, level="P3")
        newer = AlertGroupMember(
            alert_id=2,
            supplier_id=older.supplier_id,
            event_type=older.event_type,
            event_id=2,
            level="P3",
            score=60,
            updated_at=BASE + timedelta(hours=1),
            start_at=older.start_at,
            end_at=older.end_at,
            region_keys=older.region_keys,
        )
        assert representative([older, newer]).alert_id == 2
