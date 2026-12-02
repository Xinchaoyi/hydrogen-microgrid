"""Synthetic hourly profiles and reproducible electricity–hydrogen analysis."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Scenario:
    name: str
    description: str
    reference_hour: int
    initial_hydrogen: float
    solar_factor: float
    load_factor: float
    evening_extra: int
    hydrogen_demand: float


SCENARIOS = {
    "sunny": Scenario("光伏高出力", "午间光伏出力较高，观察电解制氢消纳富余电力与上网功率的关系。", 12, 24, 1.0, 1.0, 0, 0.65),
    "evening": Scenario("晚峰高负荷", "傍晚负荷抬升，观察光伏回落后燃料电池补电与并网取电的变化。", 19, 24, 0.68, 1.08, 74, 0.65),
    "constrained": Scenario("低氢库存", "初始储氢量偏低且有持续供氢需求，观察库存告警和燃料电池受限。", 20, 13, 0.79, 1.0, 0, 0.85),
}
SOURCE = "内置教学合成工况 · 24 个一小时时段 · 本地场景计算"
SOLAR = (0, 0, 0, 0, 0, 0, 3, 32, 87, 155, 218, 263, 288, 274, 239, 184, 116, 54, 12, 0, 0, 0, 0, 0)
LOAD = (72, 67, 65, 64, 66, 73, 87, 107, 121, 124, 127, 130, 125, 123, 130, 135, 142, 157, 179, 191, 182, 153, 112, 87)
EL_LIMIT = 70
FC_LIMIT = 38
GRID_LIMIT = 210
HYDROGEN_RESERVE = 10.0
HYDROGEN_CAPACITY = 42.0
ELECTROLYZER_KWH_PER_KG = 55.0
FUEL_CELL_KWH_PER_KG = 18.0
LABELS = {
    "overview": "工况概览",
    "electric": "电力平衡",
    "hydrogen": "储氢分析",
    "alert": "运行风险",
    "tariff": "分时电价",
}


def time_label(hour):
    return f"{hour:02d}:00"


def scenario_data(scenario_id):
    spec = SCENARIOS[scenario_id]
    inventory = spec.initial_hydrogen
    series = []
    for hour, (base_pv, base_load) in enumerate(zip(SOLAR, LOAD)):
        peak = 18 <= hour <= 20
        pv = round(base_pv * spec.solar_factor)
        load = round(base_load * spec.load_factor) + (spec.evening_extra if peak else 0)
        demand = spec.hydrogen_demand
        electrolyzer = min(
            EL_LIMIT,
            max(0, pv - load),
            max(0, HYDROGEN_CAPACITY - inventory + demand) * ELECTROLYZER_KWH_PER_KG,
        )
        available = inventory + electrolyzer / ELECTROLYZER_KWH_PER_KG
        served = min(available, demand)
        fuel_cell = min(
            FC_LIMIT,
            max(0, load - pv),
            max(0, available - served - HYDROGEN_RESERVE) * FUEL_CELL_KWH_PER_KG,
        ) if peak else 0
        inventory = max(0, available - served - fuel_cell / FUEL_CELL_KWH_PER_KG)
        grid = load + electrolyzer - pv - fuel_cell
        tariff = 1.14 if peak else 0.37 if hour < 7 or hour >= 23 else 0.72
        series.append({
            "hour": hour, "pv_kw": pv, "load_kw": load,
            "electrolyzer_kw": round(electrolyzer, 2), "fuel_cell_kw": round(fuel_cell, 2),
            "grid_kw": round(grid, 2), "hydrogen_kg": round(inventory, 2), "tariff": tariff,
            "hydrogen_demand_kg": demand, "hydrogen_unserved_kg": round(demand - served, 2),
        })

    return {
        "id": scenario_id, "name": spec.name, "description": spec.description,
        "reference_hour": spec.reference_hour,
        "metrics": {
            "pv_peak_kw": max(item["pv_kw"] for item in series),
            "load_peak_kw": max(item["load_kw"] for item in series),
            "hydrogen_min_kg": min(item["hydrogen_kg"] for item in series),
            "grid_energy_kwh": round(sum(max(0, item["grid_kw"]) for item in series), 2),
        },
        "limits": {"hydrogen_reserve_kg": HYDROGEN_RESERVE, "grid_limit_kw": GRID_LIMIT},
        "series": series,
        "source": SOURCE,
    }


def evidence(label, value, sample, context="时段起点"):
    return {"label": label, "value": value, "context": f"{time_label(sample['hour'])} · {context}"}


def describe(data, intent):
    series = data["series"]
    metrics = data["metrics"]
    view = series[data["reference_hour"]]
    solar_peak = max(series, key=lambda item: item["pv_kw"])
    grid_peak = max(series, key=lambda item: item["grid_kw"])
    load_peak = max(series, key=lambda item: item["load_kw"])
    lowest = min(series, key=lambda item: item["hydrogen_kg"])
    first_low = next((item for item in series if item["hydrogen_kg"] < HYDROGEN_RESERVE), None)
    first_overload = next((item for item in series if item["grid_kw"] > GRID_LIMIT), None)
    unmet = sum(item["hydrogen_unserved_kg"] for item in series)

    if intent == "electric":
        noon = series[12]
        movement = "向外送电" if noon["grid_kw"] < 0 else "向外购电" if noon["grid_kw"] > 0 else "净交换为零"
        return (
            f"12:00 光伏 {noon['pv_kw']} kW，电负荷 {noon['load_kw']} kW，电解槽用电 {noon['electrolyzer_kw']:g} kW，并网侧{movement}。",
            [
                f"购电功率峰值为 {grid_peak['grid_kw']:g} kW，出现在 {time_label(grid_peak['hour'])} 开始的时段。",
                "并网功率等于负荷加电解槽用电，再减去光伏和燃料电池供电。负值代表向外送电。",
            ],
            [
                evidence("光伏功率", f"{noon['pv_kw']} kW", noon),
                evidence("电解槽功率", f"{noon['electrolyzer_kw']:g} kW", noon),
                evidence("并网功率", f"{noon['grid_kw']:g} kW", noon, "正购负送"),
                evidence("购电峰值", f"{grid_peak['grid_kw']:g} kW", grid_peak),
            ],
        )
    if intent == "hydrogen":
        initial = SCENARIOS[data["id"]].initial_hydrogen
        reserve_note = (
            f"首个低于储备阈值的时段从 {time_label(first_low['hour'])} 开始。"
            if first_low else "全天时段末的库存均达到储备阈值。"
        )
        return (
            f"全天最低时段末库存为 {lowest['hydrogen_kg']:.2f} kg，见 {time_label(lowest['hour'])} 开始的时段。储备阈值为 {HYDROGEN_RESERVE:g} kg。",
            [
                f"日初库存 {initial:g} kg，日末库存 {series[-1]['hydrogen_kg']:.2f} kg。{reserve_note}",
                "库存由电解制氢增加，由外部用氢和燃料电池耗氢减少。阈值用于限制燃料电池进一步用氢，外部用氢仍可能使库存低于阈值。",
            ],
            [
                evidence("最低库存", f"{lowest['hydrogen_kg']:.2f} kg", lowest, "时段末库存"),
                evidence("参考时段库存", f"{view['hydrogen_kg']:.2f} kg", view, "时段末库存"),
                evidence("日末库存", f"{series[-1]['hydrogen_kg']:.2f} kg", series[-1], "时段末库存"),
            ],
        )
    if intent == "tariff":
        peak_price = max(item["tariff"] for item in series)
        low_price = min(item["tariff"] for item in series)
        grid_cost = sum(max(0, item["grid_kw"]) * item["tariff"] for item in series)
        peak_row = next(item for item in series if item["tariff"] == peak_price)
        return (
            f"购电价在 18:00–21:00 达到峰值 {peak_price:.2f} 元/kWh，低谷购电价为 {low_price:.2f} 元/kWh。",
            [
                "图表时标代表时段起点。18:00、19:00 和 20:00 三条记录均采用峰段价格。",
                f"全天正向购电为 {metrics['grid_energy_kwh']:.2f} kWh，按分时购电价累计为 {grid_cost:.2f} 元。该金额仅包含购电支出。",
            ],
            [
                evidence("首个峰价时段", f"{peak_price:.2f} 元/kWh", peak_row),
                evidence("参考时段电价", f"{view['tariff']:.2f} 元/kWh", view),
                {"label": "全天购电支出", "value": f"{grid_cost:.2f} 元", "context": "24 个时段累计"},
            ],
        )
    if intent == "alert":
        warnings = []
        rows = []
        if first_overload:
            warnings.append(f"{time_label(first_overload['hour'])} 起首次出现购电功率超限，峰值 {grid_peak['grid_kw']:g} kW，高于教学限值 {GRID_LIMIT} kW。")
            rows.append(evidence("购电峰值", f"{grid_peak['grid_kw']:g} kW", grid_peak, f"教学限值 {GRID_LIMIT} kW"))
        if first_low:
            warnings.append(f"{time_label(first_low['hour'])} 起首次出现时段末库存低于 {HYDROGEN_RESERVE:g} kg 的情况。")
            rows.append(evidence("首次低库存", f"{first_low['hydrogen_kg']:.2f} kg", first_low, "时段末库存"))
        if unmet > 0:
            warnings.append(f"合成供氢需求全天有 {unmet:.2f} kg 未满足。")
        if not warnings:
            warnings.append(f"全天购电功率未超过 {GRID_LIMIT} kW，时段末库存均达到 {HYDROGEN_RESERVE:g} kg。")
            rows.extend([
                evidence("购电峰值", f"{grid_peak['grid_kw']:g} kW", grid_peak),
                evidence("最低库存", f"{lowest['hydrogen_kg']:.2f} kg", lowest, "时段末库存"),
            ])
        return (
            warnings[0],
            warnings[1:] + ["可在工况图上复核对应时段。这些结果来自合成快照的阈值筛查。"],
            rows,
        )
    return (
        f"{data['name']}工况下，光伏峰值 {metrics['pv_peak_kw']} kW，负荷峰值 {metrics['load_peak_kw']} kW，最低时段末储氢量 {metrics['hydrogen_min_kg']:.2f} kg。",
        [
            data["description"],
            f"全天正向购电量 {metrics['grid_energy_kwh']:.2f} kWh。可继续查询电力平衡、储氢库存、分时电价或运行风险。",
        ],
        [
            evidence("光伏峰值", f"{solar_peak['pv_kw']} kW", solar_peak),
            evidence("负荷峰值", f"{load_peak['load_kw']} kW", load_peak),
            evidence("最低库存", f"{lowest['hydrogen_kg']:.2f} kg", lowest, "时段末库存"),
        ],
    )
