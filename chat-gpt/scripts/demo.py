"""Small deterministic teaching fixture. Coordinates and attributes are fictional."""
from scripts.vworld_service import compute_fire_risk, observed_basket, compute_polygon_neighbor_counts

CENTER = (36.6, 127.3)


def demo_data():
    features = []
    for row in range(-2, 3):
        for col in range(-3, 4):
            n = len(features)
            usage, structure, roof, floors = [
                ("공동주택", "철근콘크리트조", "슬라브가", 8),
                ("교육연구시설", "벽돌조", "슬라브가", 4),
                ("단독주택", "일반목구조", "기와", 1),
                ("공장시설", "일반철골조", "샌드위치패널", 2),
                ("전통시장/상점가", "일반철골조", "슬라브가", 3),
                ("창고시설", "일반철골조", "샌드위치패널", 1),
            ][n % 6]
            if not row and not col:
                usage, structure, roof, floors = "역사·터미널", "일반철골조", "슬라브가", 2
            if n == 16:
                usage, structure, roof, floors = "미확인", "미확인", None, 0
            label = "시연 역사" if n == 17 else f"시연 {usage} {n + 1}동"
            lat, lon = CENTER[0] + row * .00057, CENTER[1] + col * .00078
            y, x = .00016+(n%4)*.000025, .00022+(n%5)*.000025
            if n==17:
                x,y=.00035,.00022
            shape = [
                [(-x,-y),(x,-y),(x,y),(-x,y),(-x,-y)],
                [(-x,-y),(x,-y),(x,0),(0,0),(0,y),(-x,y),(-x,-y)],
                [(-x,-y),(x,-y),(x,y),(.4*x,y),(.4*x,0),(-.4*x,0),(-.4*x,y),(-x,y),(-x,-y)],
                [(-x,-y),(x,-y),(x,y*.55),(x*.55,y),(-x,y),(-x,-y)]
            ][(row+col*3)%4]
            ring = [[lon + dx, lat + dy] for dx, dy in shape]
            year = None if n in (16, 24) else 1980 + n % 40
            poi = 1 if n % 6 == 4 else 0

            props = dict(id=n+1, name=label, demo=True, address=f"가상도시 시연로 {n+1} (가상 주소)",
                         subdistrict="예시 구역", usage=usage, structure=structure, roof_type=roof,
                         has_real_usage=False, built_year=year, floors=floors, total_area_m2=360*floors or None,
                         centroid_lat=lat, centroid_lon=lon, data_source="교육용 가상 속성·도형",
                         sprinkler_status="미확인", fire_poi_count=poi,
                         fire_poi_types=["일반 음식점 1곳"] if poi else [], fire_poi_names=[],
                         static_basket=observed_basket(usage, structure, roof, floors))
            features.append(dict(type="Feature", properties=props, geometry=dict(type="Polygon", coordinates=[ring])))
    records = [dict(geom=f["geometry"],lat=f["properties"]["centroid_lat"],lon=f["properties"]["centroid_lon"])
               for f in features]
    for f, count in zip(features, compute_polygon_neighbor_counts(records, radius_m=20)):
        p = f["properties"]
        poi = p["fire_poi_count"]
        p.update(neighbor_count_20m=count, **compute_fire_risk(
            p["built_year"], p["structure"], p["usage"], p["floors"], count, poi, 4*poi))
    return dict(buildings=dict(type="FeatureCollection", features=features), stations=[], demo=True)
