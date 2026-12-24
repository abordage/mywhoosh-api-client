# Models

Public models are frozen. Unknown fields from the server are ignored.

## Text

`print(model)` and `str(model)` show the same text as `repr(model)`. Personal fields, tokens and long values stay hidden. `print(profile)` is `Profile()`. `print(activity)` shows the model name and `id`.

To see every field, use `model_dump()` or `model_dump_json()`. Those dumps contain personal data. Do not log them and do not put them in a public place.

```python
print(activity)
print(activity.model_dump())
print(activity.model_dump_json())
```

## Save and read back

A dumped model can be read again with `model_validate` or `model_validate_json`. The result equals the original model.

```python
saved = activity.model_dump_json()
restored = Activity.model_validate_json(saved)
```

`Activity.duration` accepts the `timedelta` and the ISO 8601 string written by `model_dump_json`.

## Change a copy

Models are frozen. `model_copy(update={...})` returns a new model and leaves the original unchanged.

```python
renamed = activity.model_copy(update={"title": "Evening ride"})
```
