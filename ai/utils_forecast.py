# ai/utils_forecast.py
from django.conf import settings
from .forecast_baseline import train_and_save_baseline, load_and_forecast
import pandas as pd

def train_from_ai_data(filename="demo_bus_occupancy.csv",
                       model_name="forecast_baseline_v1.json") -> str:
    dataset_path = str(settings.AI_DATA_DIR / filename)
    models_dir   = str(settings.AI_MODELS_DIR)
    return train_and_save_baseline(dataset_path=dataset_path,
                                   models_dir=models_dir,
                                   model_name=model_name)

def predict_next_days(model_name="forecast_baseline_v1.json",
                      days: int = 14) -> pd.DataFrame:
    model_path = str(settings.AI_MODELS_DIR / model_name)
    return load_and_forecast(model_path, horizon_days=days)

# ai/utils_forecast.py (agrega esto)
import json
import pandas as pd

def predict_route_for_dates(route: str, dates, model_name="forecast_baseline_v1.json"):
    model_path = settings.AI_MODELS_DIR / model_name
    with open(model_path, "r", encoding="utf-8") as f:
        model = json.load(f)

    if route not in model["routes"]:
        raise ValueError(f"No hay parámetros guardados para la ruta: {route}")

    p = model["routes"][route]
    cap           = int(p["capacity"])
    base          = float(p["ma7_base"])
    weekly_means  = p["weekly_means"]
    weekly_global = float(p["weekly_global_mean"])
    trend         = float(p["trend"])
    last_date     = pd.to_datetime(p["last_date"])

    ds = pd.to_datetime(pd.Series(dates))
    rows = []
    for dt in ds:
        days_ahead = (dt - last_date).days
        season_adj = weekly_means[int(dt.weekday())] - weekly_global
        yhat = base + season_adj + 0.25 * trend * max(0, days_ahead)
        yhat = int(max(0, min(cap, round(yhat))))
        rows.append({"route": route, "date": dt.date().isoformat(), "yhat": yhat, "capacity": cap})
    return pd.DataFrame(rows)
