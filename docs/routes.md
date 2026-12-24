# Routes

`list_routes` returns the free-ride route catalog. Results keep the server order. A world without routes adds nothing. The library does not cache the catalog. The download is about 160 KB. Keep the result if you need it more than once.

```python
routes = [
    route
    for route in client.list_routes()
    if route.available_for_free_ride and route.distance_km <= 30
]
routes.sort(key=lambda route: route.elevation_m)
for route in routes:
    print(route.world, route.name, route.distance_km, route.elevation_m)
```

| Field | Meaning |
| --- | --- |
| `Route.id` | identifier, string |
| `Route.name` | text |
| `Route.world` | world name |
| `Route.distance_km` | km |
| `Route.elevation_m` | elevation gain, m |
| `Route.difficulty` | integer as sent by the server |
| `Route.type` | `circuit`, `sprint`, `sprint_with_loop` or `unknown` |
| `Route.description` | text |
| `Route.available_for_free_ride` | bool |
| `Route.segments` | climbs and sprints on the route |

`elevation_m` is elevation gain, not altitude above sea level. An empty description is `None`. An unknown route type is `unknown`. An invalid field raises `ResponseError` that names the field and does not include the value.

`id`, `name` and `world` are shown in `repr`.

## Segments

Each route lists climbs and sprints from the same catalog response. Segment order is the order sent by the server. The library does not check whether that order follows the route. A segment id is unique inside one world. The same id can appear in two worlds. A route reference to a missing segment is skipped.

| Field | Meaning |
| --- | --- |
| `RouteSegment.id` | identifier, string |
| `RouteSegment.name` | text, surrounding spaces removed |
| `RouteSegment.type` | `climb`, `sprint` or `unknown` |
| `RouteSegment.distance_km` | km |
| `RouteSegment.elevation_m` | elevation gain, m |
| `RouteSegment.description` | text |

A sprint can have `elevation_m` of `0`. An empty description is `None`. An unknown segment type is `unknown`. Missing segment lists mean the route has no segments.

`id`, `name` and `type` are shown in `repr`.

```python
from mywhoosh_api_client import RouteSegmentType

climbs = []
for route in client.list_routes():
    for segment in route.segments:
        if segment.type is RouteSegmentType.CLIMB and segment.distance_km >= 5:
            climbs.append((route, segment))
climbs.sort(key=lambda item: item[1].elevation_m)
for route, segment in climbs:
    print(route.world, route.name, segment.name, segment.elevation_m)
```

`Activity.route_name` can match `Route.name`. Route names are not unique, so collect every route with that name.

```python
routes = client.list_routes()
for activity in client.iter_activities():
    matches = [route for route in routes if route.name == activity.route_name]
    print(activity.id, [route.id for route in matches])
```
