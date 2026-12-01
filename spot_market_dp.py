"""电力现货市场负电价消纳与日前偏差套利 41 状态动态规划（DP）求解引擎。

与云端集群 `track_b_spot_market_megascale.py` 数学同源：
- 状态空间：SOC ∈ [10%, 90%]，步长 2%（共 41 个离散状态，初始态 50%）。
- 交易机制：日前偏差双侧惩罚（0.25 元/kWh）+ 现货实时电价清算 + 午间负电价段主动蓄能
  + 负电价时段防倒送弃光（net_load < 0 且 spot_price <= 0 时强制弃电防亏损）+ 锂电退化成本（0.08 元/kWh）。
- 对比基准：
  1) No-BESS（无储能直接参与现货结算与午间弃光）；
  2) Rule（传统谷充峰放固定分时规则：0–6 点满充、18–21 点满放）；
  3) Spot-DP（41 状态精确全局动态规划最优控制）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import numpy as np

BASE_LOAD_KW = [
    180.0, 170.0, 165.0, 160.0, 165.0, 185.0, 230.0, 310.0,
    430.0, 510.0, 540.0, 480.0, 410.0, 440.0, 520.0, 560.0,
    580.0, 600.0, 570.0, 520.0, 450.0, 360.0, 280.0, 210.0,
]

BASE_PV_KW = [
      0.0,   0.0,   0.0,   0.0,   0.0,   0.0,  20.0,  95.0,
    220.0, 350.0, 440.0, 520.0, 590.0, 580.0, 520.0, 410.0,
    270.0, 140.0,  40.0,   0.0,   0.0,   0.0,   0.0,   0.0,
]

DEFAULT_CAP_KWH = 1000.0
DEFAULT_P_MAX_KW = 300.0
DEFAULT_ETA = 0.95
DEFAULT_DEG_COST = 0.08
DEFAULT_DEV_PENALTY = 0.25
INF = 1e18


@dataclass
class SpotDayProfile:
    day_id: str
    title: str
    subtitle: str
    pv_da_kw: list[float]
    pv_rt_kw: list[float]
    load_da_kw: list[float]
    load_rt_kw: list[float]
    spot_price_yuan: list[float]


def _build_transitions(cap_kwh: float, p_max_kw: float, eta: float, deg_cost: float):
    soc_states = [i / 100.0 for i in range(10, 91, 2)]
    n_states = len(soc_states)
    init_idx = soc_states.index(0.50)
    step_e = 0.02 * cap_kwh

    max_up = int(p_max_kw * eta / step_e) + 1
    max_dn = int(p_max_kw / (eta * step_e)) + 1
    trans: list[list[tuple[int, float, float, float, float]]] = [[] for _ in range(n_states)]
    for i in range(n_states):
        j_lo = max(0, i - max_dn)
        j_hi = min(n_states - 1, i + max_up)
        for j in range(j_lo, j_hi + 1):
            de = (j - i) * step_e
            if de > 0.0:
                pc = de / eta
                if pc > p_max_kw + 1e-9:
                    continue
                pd = 0.0
            elif de < 0.0:
                pd = (-de) * eta
                if pd > p_max_kw + 1e-9:
                    continue
                pc = 0.0
            else:
                pc = 0.0
                pd = 0.0
            trans[i].append((j, pc, pd, pc - pd, (pc + pd) * deg_cost))
    return soc_states, init_idx, step_e, trans


def solve_spot_day(
    pv_rt: Iterable[float],
    load_rt: Iterable[float],
    pv_da: Iterable[float],
    load_da: Iterable[float],
    spot_price: Iterable[float],
    cap_kwh: float = DEFAULT_CAP_KWH,
    p_max_kw: float = DEFAULT_P_MAX_KW,
    eta: float = DEFAULT_ETA,
    deg_cost: float = DEFAULT_DEG_COST,
    dev_penalty: float = DEFAULT_DEV_PENALTY,
) -> dict:
    """对单日 24 小时现货序列求解 No-BESS / Rule / Spot-DP 三策略全量指标与轨迹。"""
    pv_rt_arr = [float(x) for x in pv_rt]
    load_rt_arr = [float(x) for x in load_rt]
    pv_da_arr = [float(x) for x in pv_da]
    load_da_arr = [float(x) for x in load_da]
    price_arr = [float(x) for x in spot_price]

    soc_states, init_idx, step_e, trans = _build_transitions(cap_kwh, p_max_kw, eta, deg_cost)
    n_states = len(soc_states)

    dev_costs = [
        abs((load_rt_arr[t] - pv_rt_arr[t]) - (load_da_arr[t] - pv_da_arr[t])) * dev_penalty
        for t in range(24)
    ]

    # 1. No-BESS 基准
    cost_nobess = 0.0
    curt_nobess_kwh = 0.0
    hourly_cost_nobess = []
    hourly_curt_nobess = []
    for t in range(24):
        pr = price_arr[t]
        g = load_rt_arr[t] - pv_rt_arr[t]
        c_kwh = 0.0
        if g < 0.0 and pr <= 0.0:
            c_kwh = -g
            curt_nobess_kwh += c_kwh
            g = 0.0
        step_c = g * pr + dev_costs[t]
        cost_nobess += step_c
        hourly_cost_nobess.append(round(step_c, 2))
        hourly_curt_nobess.append(round(c_kwh, 2))

    # 2. Rule 固定谷充峰放策略
    rule_high = [max(item[0] for item in trans[i]) for i in range(n_states)]
    rule_low = [min(item[0] for item in trans[i]) for i in range(n_states)]
    rule_close = [min(trans[i], key=lambda item: abs(item[0] - init_idx))[0] for i in range(n_states)]

    cost_rule = 0.0
    curt_rule_kwh = 0.0
    soc_rule = [soc_states[init_idx]]
    p_rule = []
    hourly_cost_rule = []
    curr = init_idx
    for t in range(24):
        if 0 <= t <= 6:
            nxt = rule_high[curr]
        elif 18 <= t <= 21:
            nxt = rule_low[curr]
        elif t == 23:
            nxt = rule_close[curr]
        else:
            nxt = curr
        de = (nxt - curr) * step_e
        pc = de / eta if de > 0.0 else 0.0
        pd = (-de) * eta if de < 0.0 else 0.0
        pr = price_arr[t]
        g = load_rt_arr[t] - pv_rt_arr[t] + pc - pd
        if g < 0.0 and pr <= 0.0:
            curt_rule_kwh += -g
            g = 0.0
        step_c = g * pr + (pc + pd) * deg_cost + dev_costs[t]
        cost_rule += step_c
        hourly_cost_rule.append(round(step_c, 2))
        p_rule.append(round(pc - pd, 2))
        curr = nxt
        soc_rule.append(round(soc_states[curr] * 100.0, 1))
    cost_rule -= (curr - init_idx) * step_e * 0.28

    # 3. 41 状态精确现货动态规划
    tables: list[list[float] | None] = [None] * 25
    dp_next = [INF] * n_states
    dp_next[init_idx] = 0.0
    tables[24] = dp_next

    for t in range(23, -1, -1):
        pr = price_arr[t]
        net_b = load_rt_arr[t] - pv_rt_arr[t]
        dc = dev_costs[t]
        neg_pr = pr <= 0.0
        dp_curr = [INF] * n_states
        for i in range(n_states):
            best = INF
            for j, _, _, delta_p, deg in trans[i]:
                nxt_v = dp_next[j]
                if nxt_v >= INF:
                    continue
                g = net_b + delta_p
                if g < 0.0 and neg_pr:
                    g = 0.0
                c = g * pr + deg + dc + nxt_v
                if c < best:
                    best = c
            dp_curr[i] = best
        dp_next = dp_curr
        tables[t] = dp_curr

    curr = init_idx
    cost_dp = 0.0
    curt_dp_kwh = 0.0
    neg_absorb_kwh = 0.0
    p_dp = []
    soc_dp = [round(soc_states[init_idx] * 100.0, 1)]
    grid_dp = []
    hourly_cost_dp = []
    hourly_curt_dp = []

    for t in range(24):
        pr = price_arr[t]
        net_b = load_rt_arr[t] - pv_rt_arr[t]
        dc = dev_costs[t]
        neg_pr = pr <= 0.0
        best_j = curr
        best_v = INF
        best_pc = 0.0
        best_pd = 0.0
        best_delta = 0.0
        for j, pc, pd, delta_p, deg in trans[curr]:
            nxt_v = tables[t + 1][j]
            if nxt_v >= INF:
                continue
            g = net_b + delta_p
            if g < 0.0 and neg_pr:
                g = 0.0
            v = g * pr + deg + dc + nxt_v
            if v < best_v:
                best_v = v
                best_j = j
                best_pc = pc
                best_pd = pd
                best_delta = delta_p

        g = net_b + best_delta
        c_kwh = 0.0
        if g < 0.0 and neg_pr:
            c_kwh = -g
            curt_dp_kwh += c_kwh
            g = 0.0
        if neg_pr and best_pc > 0.0:
            neg_absorb_kwh += best_pc

        step_c = g * pr + (best_pc + best_pd) * deg_cost + dc
        cost_dp += step_c
        p_dp.append(round(best_pc - best_pd, 2))
        grid_dp.append(round(g, 2))
        hourly_cost_dp.append(round(step_c, 2))
        hourly_curt_dp.append(round(c_kwh, 2))
        curr = best_j
        soc_dp.append(round(soc_states[curr] * 100.0, 1))

    total_pv = max(1e-6, sum(pv_rt_arr))
    return {
        "metrics": {
            "cost_nobess_yuan": round(cost_nobess, 2),
            "cost_rule_yuan": round(cost_rule, 2),
            "cost_dp_yuan": round(cost_dp, 2),
            "save_vs_nobess_yuan": round(cost_nobess - cost_dp, 2),
            "extra_vs_rule_yuan": round(cost_rule - cost_dp, 2),
            "curtail_nobess_pct": round(curt_nobess_kwh / total_pv * 100.0, 2),
            "curtail_dp_pct": round(curt_dp_kwh / total_pv * 100.0, 2),
            "curtail_nobess_kwh": round(curt_nobess_kwh, 1),
            "curtail_dp_kwh": round(curt_dp_kwh, 1),
            "neg_price_charge_kwh": round(neg_absorb_kwh, 1),
            "deviation_penalty_yuan": round(sum(dev_costs), 2),
            "total_pv_kwh": round(total_pv, 1),
            "total_load_kwh": round(sum(load_rt_arr), 1),
        },
        "series": {
            "hours": list(range(24)),
            "pv_da_kw": [round(x, 1) for x in pv_da_arr],
            "pv_rt_kw": [round(x, 1) for x in pv_rt_arr],
            "load_da_kw": [round(x, 1) for x in load_da_arr],
            "load_rt_kw": [round(x, 1) for x in load_rt_arr],
            "spot_price_yuan": [round(x, 4) for x in price_arr],
            "p_bess_dp_kw": p_dp,
            "p_bess_rule_kw": p_rule,
            "soc_dp_pct": soc_dp[1:],
            "soc_rule_pct": soc_rule[1:],
            "grid_dp_kw": grid_dp,
            "hourly_cost_nobess": hourly_cost_nobess,
            "hourly_cost_rule": hourly_cost_rule,
            "hourly_cost_dp": hourly_cost_dp,
            "hourly_curt_nobess_kwh": hourly_curt_nobess,
            "hourly_curt_dp_kwh": hourly_curt_dp,
        },
    }


def make_typical_profiles() -> list[SpotDayProfile]:
    """构造 3 类具有代表性的省级电力现货典型日场景。"""
    # 场景 1：正电价峰谷日（无负电价，午间平价谷 + 高晚峰）
    p1_pv_da = [round(x * 0.95, 1) for x in BASE_PV_KW]
    p1_load_da = [round(x * 1.00, 1) for x in BASE_LOAD_KW]
    p1_pv_rt = [round(v * (0.94 if 10 <= t <= 15 else 1.02), 1) for t, v in enumerate(p1_pv_da)]
    p1_load_rt = [round(v * (1.03 if 16 <= t <= 20 else 0.98), 1) for t, v in enumerate(p1_load_da)]
    p1_price = [
        0.27, 0.25, 0.24, 0.24, 0.26, 0.29, 0.32, 0.54,
        0.58, 0.62, 0.56, 0.22, 0.18, 0.16, 0.19, 0.25,
        0.64, 0.68, 1.38, 1.46, 1.42, 1.32, 0.60, 0.52,
    ]

    # 场景 2：午间中度负电价日（-0.06 元/kWh，高光伏出力冲破负荷形成负电价窗口）
    p2_pv_da = [round(x * 1.18, 1) for x in BASE_PV_KW]
    p2_load_da = [round(x * 0.92, 1) for x in BASE_LOAD_KW]
    p2_pv_rt = [round(v * (1.10 if 11 <= t <= 15 else 0.97), 1) for t, v in enumerate(p2_pv_da)]
    p2_load_rt = [round(v * (0.95 if 11 <= t <= 14 else 1.04), 1) for t, v in enumerate(p2_load_da)]
    p2_price = [
        0.28, 0.26, 0.25, 0.24, 0.25, 0.28, 0.31, 0.52,
        0.56, 0.60, 0.52, -0.045, -0.062, -0.068, -0.058, -0.032,
        0.61, 0.66, 1.48, 1.62, 1.56, 1.42, 0.58, 0.50,
    ]

    # 场景 3：深负电价冲击 + 晚峰高价套利日（-0.12 元/kWh 午间强倒贴 + 1.80 元/kWh 晚高峰）
    p3_pv_da = [round(x * 1.28, 1) for x in BASE_PV_KW]
    p3_load_da = [round(x * 0.85, 1) for x in BASE_LOAD_KW]
    p3_pv_rt = [round(v * (1.14 if 11 <= t <= 15 else 0.95), 1) for t, v in enumerate(p3_pv_da)]
    p3_load_rt = [round(v * (0.91 if 11 <= t <= 15 else 1.06), 1) for t, v in enumerate(p3_load_da)]
    p3_price = [
        0.30, 0.29, 0.27, 0.26, 0.27, 0.29, 0.33, 0.55,
        0.61, 0.64, 0.54, -0.095, -0.118, -0.122, -0.112, -0.088,
        0.65, 0.70, 1.68, 1.82, 1.79, 1.62, 0.62, 0.53,
    ]

    return [
        SpotDayProfile(
            day_id="deep_neg",
            title="午间深负电价与高晚峰日",
            subtitle="光伏大发叠加低负荷导致 11–15h 跌穿 -0.12 元/kWh，晚峰涨至 1.82 元/kWh",
            pv_da_kw=p3_pv_da,
            pv_rt_kw=p3_pv_rt,
            load_da_kw=p3_load_da,
            load_rt_kw=p3_load_rt,
            spot_price_yuan=p3_price,
        ),
        SpotDayProfile(
            day_id="mid_neg",
            title="午间轻度负电价典型日",
            subtitle="11–15h 现货电价维持 -0.06 元/kWh 区间，常规分时策略错失午间倒贴窗口",
            pv_da_kw=p2_pv_da,
            pv_rt_kw=p2_pv_rt,
            load_da_kw=p2_load_da,
            load_rt_kw=p2_load_rt,
            spot_price_yuan=p2_price,
        ),
        SpotDayProfile(
            day_id="normal_pos",
            title="正电价峰谷常规交易日",
            subtitle="午间平抑至 0.16–0.22 元/kWh 低价带，41 状态 DP 精准避开清晨次低谷并转蓄午间",
            pv_da_kw=p1_pv_da,
            pv_rt_kw=p1_pv_rt,
            load_da_kw=p1_load_da,
            load_rt_kw=p1_load_rt,
            spot_price_yuan=p1_price,
        ),
    ]
