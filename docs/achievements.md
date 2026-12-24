# Achievements

`list_achievements` returns achievements with the account progress. Results keep the catalog order. The session must contain `whoosh_id`. The method sends two requests and does not cache either response. The catalog download is about 146 KB. Keep the result if you need it more than once.

`completed` is the flag sent by the server. It is not a comparison of `progress` and `goal`. `progress` is `None` when the server sent no progress record. Conquer achievements for a world can have `progress` `None` even though the official app shows progress.

The unit of `goal` and `progress` depends on the achievement and is named in `description`. Time is in minutes, even when the description uses hours.

A route achievement is awarded for a Free Ride. An unfinished achievement does not prove that the route was not ridden.

| Field | Meaning |
| --- | --- |
| `Achievement.id` | identifier, string |
| `Achievement.name` | text, surrounding spaces removed |
| `Achievement.description` | text, surrounding spaces removed |
| `Achievement.category` | `general`, `world`, `arcade` or `unknown` |
| `Achievement.goal` | target value |
| `Achievement.progress` | current value, or `None` |
| `Achievement.completed` | bool from the server |
| `Achievement.route_id` | route identifier, same as `Route.id` |

An empty description is `None`. An unknown category is `unknown`. An invalid field raises `ResponseError` that names the field and does not include the value.

`id`, `name` and `category` are shown in `repr`. Progress and completion are omitted from `repr`.

## Unfinished route achievements

```python
remaining = {
    achievement.route_id
    for achievement in client.list_achievements()
    if achievement.route_id is not None and not achievement.completed
}
for route in client.list_routes():
    if route.id in remaining and route.available_for_free_ride:
        print(route.world, route.name, route.distance_km)
```
