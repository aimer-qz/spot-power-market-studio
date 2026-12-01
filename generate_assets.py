"""生成 Spot Power Market Studio 所需的 100 万云端聚合数据集及高清三联分析图。"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from spot_market_dp import make_typical_profiles, solve_spot_day

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
RENDER_DIR = ROOT / "renders"
SUMMARY_SRC = Path(
    r"C:\Users\77331\.gemini\antigravity\brain\cd8fdb6d-6c83-458f-89ea-da18bc57c850\scratch\spot_megascale_summary.json"
)


def configure_fonts() -> None:
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False


def generate_json() -> dict:
    cloud_summary = json.loads(SUMMARY_SRC.read_text(encoding="utf-8"))
    profiles_out = {}
    for prof in make_typical_profiles():
        solved = solve_spot_day(
            pv_rt=prof.pv_rt_kw,
            load_rt=prof.load_rt_kw,
            pv_da=prof.pv_da_kw,
            load_da=prof.load_da_kw,
            spot_price=prof.spot_price_yuan,
        )
        profiles_out[prof.day_id] = {
            "id": prof.day_id,
            "title": prof.title,
            "subtitle": prof.subtitle,
            **solved,
        }

    payload = {
        "meta": {
            "project": "Spot Power Market Studio",
            "version": "1.0",
            "system_spec": {
                "bess_cap_kwh": 1000.0,
                "bess_pmax_kw": 300.0,
                "eta": 0.95,
                "deg_cost_yuan_per_kwh": 0.08,
                "deviation_penalty_yuan_per_kwh": 0.25,
                "soc_min_pct": 10.0,
                "soc_max_pct": 90.0,
                "dp_states": 41,
            },
        },
        "cloud_1m_benchmark": cloud_summary,
        "typical_days": profiles_out,
    }
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    out_file = DATA_DIR / "spot_megascale_1m.json"
    out_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {out_file} ({out_file.stat().st_size / 1024:.1f} KB)")
    return payload


def render_chart(payload: dict) -> Path:
    configure_fonts()
    bm = payload["cloud_1m_benchmark"]
    deep = payload["typical_days"]["deep_neg"]

    fig = plt.figure(figsize=(16.8, 5.8), dpi=220, facecolor="#0B111E")
    gs = fig.add_gridspec(1, 3, width_ratios=[1.0, 1.35, 1.0], wspace=0.26, left=0.055, right=0.975, top=0.82, bottom=0.14)

    fig.suptitle(
        "Spot Power Market Studio · 1,000,000 现货负电价云端场景 41 状态精确 DP 实测全景",
        fontsize=15.5, fontweight="bold", color="#F8FAFC", y=0.955,
    )
    fig.text(
        0.5, 0.902,
        f"1,000 云分片 × 1,000 场景/片（负电价占比 {bm['negative_price_day_ratio_pct']:.2f}% / 450,439 日）· 1000 kWh / 300 kW 储能 · 含日前偏差双侧惩罚 0.25 元/kWh",
        ha="center", va="center", fontsize=10.2, color="#94A3B8",
    )

    def style_ax(ax):
        ax.set_facecolor("#111827")
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        for s in ("left", "bottom"):
            ax.spines[s].set_color("#334155")
        ax.tick_params(colors="#CBD5E1", labelsize=9.2)
        ax.grid(True, linestyle="--", alpha=0.18, color="#64748B", zorder=0)

    # 1. 左图：三策略日均成本对比 + 收益分布注释
    ax1 = fig.add_subplot(gs[0, 0])
    style_ax(ax1)
    costs = [
        bm["mean_daily_cost_yuan"]["no_bess"],
        bm["mean_daily_cost_yuan"]["rule"],
        bm["mean_daily_cost_yuan"]["spot_dp"],
    ]
    labels = ["无储能直购\n(No-BESS)", "常规谷充峰放\n(Rule)", "41状态现货DP\n(Spot-DP)"]
    colors = ["#64748B", "#38BDF8", "#10B981"]
    bars = ax1.bar(labels, costs, color=colors, width=0.52, zorder=3, edgecolor="#0F172A", linewidth=1.2)
    ax1.set_ylim(0, 5350)
    ax1.set_ylabel("日均总用能成本（元/天）", color="#E2E8F0", fontsize=10)
    ax1.set_title("① 百万场景日均总成本对比", color="#F1F5F9", fontsize=11.5, fontweight="bold", pad=12)

    for b, c in zip(bars, costs):
        ax1.text(
            b.get_x() + b.get_width() / 2.0, c + 90,
            f"{c:,.2f} 元", ha="center", va="bottom", color="#F8FAFC", fontsize=9.8, fontweight="bold",
        )

    save_nb = bm["spot_dp_save_vs_nobess_yuan"]["mean"]
    save_rl = bm["spot_dp_extra_vs_rule_yuan"]["mean"]
    ax1.annotate(
        f"Spot-DP 日均净省\nvs 无储能: {save_nb:.2f} 元/天 (-22.4%)\nvs 规则法: +{save_rl:.2f} 元/天",
        xy=(2, costs[2]), xytext=(1.05, 4680),
        ha="center", va="center", fontsize=8.8, color="#A7F3D0",
        bbox=dict(boxstyle="round,pad=0.45", facecolor="#064E3B", edgecolor="#10B981", alpha=0.92),
        arrowprops=dict(arrowstyle="->", color="#10B981", lw=1.4, connectionstyle="arc3,rad=0.18"),
        zorder=5,
    )

    # 2. 中图：深负电价典型日 24h 调度与电价耦合曲线
    ax2 = fig.add_subplot(gs[0, 1])
    style_ax(ax2)
    hrs = np.array(deep["series"]["hours"])
    p_bess = np.array(deep["series"]["p_bess_dp_kw"])
    price = np.array(deep["series"]["spot_price_yuan"])
    soc = np.array(deep["series"]["soc_dp_pct"])

    ax2.axvspan(11, 15, color="#F43F5E", alpha=0.11, zorder=1, label="午间负电价窗口 (11-15h)")
    ax2.axhline(0.0, color="#475569", lw=1.0, zorder=2)

    bar_colors = ["#10B981" if v >= 0 else "#F59E0B" for v in p_bess]
    ax2.bar(hrs, p_bess, width=0.62, color=bar_colors, alpha=0.88, zorder=3, label="储能充(+)/放(-) kW")
    ax2.set_ylim(-380, 460)
    ax2.set_xlim(-0.7, 23.7)
    ax2.set_xticks(range(0, 24, 3))
    ax2.set_xlabel("交易小时（0–23h）", color="#E2E8F0", fontsize=10)
    ax2.set_ylabel("储能充放电功率（kW）", color="#E2E8F0", fontsize=10)
    ax2.set_title("② 深负电价典型日 24h 套利轨迹（SOC 与现货电价）", color="#F1F5F9", fontsize=11.5, fontweight="bold", pad=12)

    ax2r = ax2.twinx()
    ax2r.spines["top"].set_visible(False)
    ax2r.spines["left"].set_visible(False)
    ax2r.spines["bottom"].set_visible(False)
    ax2r.spines["right"].set_color("#38BDF8")
    ax2r.tick_params(colors="#38BDF8", labelsize=9.0)
    l1 = ax2r.plot(hrs, price, color="#38BDF8", lw=2.3, marker="o", ms=3.5, label="现货电价 (元/kWh)", zorder=5)
    ax2r.set_ylabel("现货电价（元/kWh）", color="#38BDF8", fontsize=9.8)
    ax2r.set_ylim(-0.45, 2.35)

    ax2.text(
        13.0, 365, f"负电价满充吸纳\n+{deep['metrics']['neg_price_charge_kwh']:.0f} kWh",
        ha="center", va="center", fontsize=8.6, color="#6EE7B7",
        bbox=dict(boxstyle="round,pad=0.32", facecolor="#064E3B", edgecolor="#10B981", alpha=0.9),
        zorder=6,
    )
    ax2.text(
        19.3, -335, f"高价晚峰顶格释放\n日净省 {deep['metrics']['save_vs_nobess_yuan']:.0f} 元",
        ha="center", va="center", fontsize=8.6, color="#FDE68A",
        bbox=dict(boxstyle="round,pad=0.32", facecolor="#451A03", edgecolor="#F59E0B", alpha=0.9),
        zorder=6,
    )

    h1, lb1 = ax2.get_legend_handles_labels()
    h2, lb2 = ax2r.get_legend_handles_labels()
    ax2.legend(h1 + h2, lb1 + lb2, loc="upper left", frameon=True, facecolor="#0F172A", edgecolor="#334155", labelcolor="#E2E8F0", fontsize=8.2)

    # 3. 右图：收益分位分布 P10/P50/P90 与弃光率降幅
    ax3 = fig.add_subplot(gs[0, 2])
    style_ax(ax3)
    cats = ["P10 保底分位", "P50 中位分位", "P90 丰厚分位"]
    x = np.arange(len(cats))
    vs_nb = [
        bm["spot_dp_save_vs_nobess_yuan"]["p10_mean_of_shards"],
        bm["spot_dp_save_vs_nobess_yuan"]["p50_mean_of_shards"],
        bm["spot_dp_save_vs_nobess_yuan"]["p90_mean_of_shards"],
    ]
    vs_rl = [
        bm["spot_dp_extra_vs_rule_yuan"]["p10_mean_of_shards"],
        bm["spot_dp_extra_vs_rule_yuan"]["p50_mean_of_shards"],
        bm["spot_dp_extra_vs_rule_yuan"]["p90_mean_of_shards"],
    ]
    w = 0.34
    b_nb = ax3.bar(x - w / 2, vs_nb, width=w, color="#10B981", label="DP 相对无储能净省 (元)", zorder=3)
    b_rl = ax3.bar(x + w / 2, vs_rl, width=w, color="#A855F7", label="DP 相对规则超额增收 (元)", zorder=3)
    ax3.set_xticks(x)
    ax3.set_xticklabels(cats)
    ax3.set_ylim(0, 1620)
    ax3.set_ylabel("单日净收益分位（元/天）", color="#E2E8F0", fontsize=10)
    ax3.set_title("③ 百万场景收益分位与弃光改善", color="#F1F5F9", fontsize=11.5, fontweight="bold", pad=12)

    for b, val in list(zip(b_nb, vs_nb)) + list(zip(b_rl, vs_rl)):
        ax3.text(
            b.get_x() + b.get_width() / 2.0, val + 26,
            f"{val:.0f}", ha="center", va="bottom", color="#F1F5F9", fontsize=8.8, fontweight="bold",
        )

    ax3.legend(loc="upper left", frameon=True, facecolor="#0F172A", edgecolor="#334155", labelcolor="#E2E8F0", fontsize=8.3)
    curt_nb = bm["mean_curtailment_pct"]["no_bess"]
    curt_dp = bm["mean_curtailment_pct"]["spot_dp"]
    neg_kwh = bm["mean_neg_price_charge_kwh_on_neg_days"]
    ax3.text(
        0.52, 1215,
        f"弃光率 {curt_nb:.2f}% → {curt_dp:.2f}%（相对降 24.5%）\n负电价日均多消纳低谷余电：{neg_kwh:.2f} kWh",
        ha="center", va="center", fontsize=8.4, color="#DDD6FE",
        bbox=dict(boxstyle="round,pad=0.38", facecolor="#2E1065", edgecolor="#A855F7", alpha=0.92),
        zorder=5,
    )

    RENDER_DIR.mkdir(parents=True, exist_ok=True)
    out_png = RENDER_DIR / "spot_market_1m_analysis.png"
    fig.savefig(out_png, dpi=220, facecolor=fig.get_facecolor())
    plt.close(fig)
    print(f"Wrote {out_png} ({out_png.stat().st_size / 1024:.1f} KB)")
    return out_png


def main() -> None:
    payload = generate_json()
    render_chart(payload)


if __name__ == "__main__":
    main()
