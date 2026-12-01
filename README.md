# Spot Power Market Studio · 省级电力现货负电价与弃光套利工作台

[![Live Demo](https://img.shields.io/badge/Live_Studio-Spot_Power_Market-10B981?style=for-the-badge)](https://aimer-qz.github.io/spot-power-market-studio/)
[![Cloud Scale](https://img.shields.io/badge/Cloud_Scenarios-1,000,000-38BDF8?style=for-the-badge)](#1000000-场景云端压力测试实测结果)
[![Algorithm](https://img.shields.io/badge/Solver-41_State_Spot_DP-A855F7?style=for-the-badge)](#核心算法与物理建模)

面向省级新能源电力现货市场的工业级储能最优调度工作台，结合 **41 状态全局动态规划（Spot-DP）** 与跨云分布式集群产出的 **1,000,000 组现货负电价/日前偏差随机场景**，系统量化光储微电网在午间负电价倒贴吸纳、防倒送主动弃光约束与晚峰高电价放电下的套利收益及边界鲁棒性。

![Spot Power Market 1M Analysis](renders/spot_market_1m_analysis.png)

---

## 1,000,000 场景云端压力测试实测结果

在 1,000 个云端算力分片（每片 1,000 组随机现货天气与价格曲线，共 **1,000,000 组完整 24 小时出清样本**，标准配置 `1000 kWh / 300 kW`，充放效率 `0.95`，退化成本 `0.08 元/kWh`，日前偏差双侧惩罚 `0.25 元/kWh`）上的实测对比：

| 对比指标 | 无储能直购 (No-BESS) | 传统固定谷充峰放 (Rule) | 41 状态精确现货 DP (Spot-DP) |
| :--- | :---: | :---: | :---: |
| **日均总用能成本** | `4,411.35 元/天` | `3,717.85 元/天` | **`3,425.38 元/天`** |
| **相对 No-BESS 日均净省** | 基准 (`0.00`) | `693.50 元/天` | **`985.97 元/天`**（降本 `22.35%`） |
| **相对传统规则超额增收** | — | 基准 (`0.00`) | **`+292.47 元/天`** |
| **全样本收益分位均值 (P10 / P50 / P90)** | — | — | `732.38` / `985.45` / **`1,240.96 元/天`** |
| **超规则收益分位均值 (P10 / P50 / P90)** | — | — | `+153.71` / `+294.28` / **`+425.51 元/天`** |
| **系统日均光伏弃光率** | `4.57%` | — | **`3.45%`**（相对压降 `24.5%`） |
| **负电价日占比与午间低谷吸纳** | `450,439` 日 (`45.04%`) | 错过午间负电价 | 负电价日均多消纳 **`842.11 kWh`** |

### 核心规律发现
1. **常规固定分时规则正在“双向踏空”**：传统仅按 `0–6h` 谷充电、`18–21h` 峰放电的规则在 `45.04%` 的午间负电价日里，清晨提前把电池充满，导致中午 11–15 点电价跌至 `-0.12 ~ 0.00 元/kWh` 倒贴钱时只能干瞪眼被迫弃光；
2. **两充两放经济自适应**：41 状态精确 DP 会在 `07–10h` 早平段高价前先局部释放余电腾空库容，并在 `11–15h` 负电价时段顶格吸纳免费/倒贴余电，将 SOC 精准拉满后在 `18–21h` 高电价晚峰顶格释放，在保持零黑箱调参下稳吃平均 **292.47 元/天** 超额利润。

---

## 核心算法与物理建模

1. **状态与转移网格**：将荷电状态 $\text{SOC} \in [10\%, 90\%]$ 均分为 41 个离散状态（步长 `2%`），设定日始末循环约束 $\text{SOC}_0 = \text{SOC}_{24} = 50\%$，覆盖全阶段逆推 Bellman 最优方程：
   $$V_t(s) = \min_{s' \in \mathcal{T}(s)} \left[ C_{\text{spot},t}(s, s') + C_{\text{deg}}(s, s') + C_{\text{dev},t} + V_{t+1}(s') \right]$$
2. **负电价市场清结算规则**：实时购电净功率 $g_t = L_t^{\text{rt}} - P_t^{\text{pv,rt}} + P_t^{\text{chg}} - P_t^{\text{dis}}$。当 $g_t < 0$ 且实时现货电价 $p_t \le 0$ 时，逆流上网反遭倒扣收益，系统自动截断多余光伏（记录弃光量 $\max(0, -g_t)$）。
3. **前端零延迟实时交互求解**：[index.html](index.html) 内置与 Python 引擎逐行等效的 41 状态 JS DP 引擎，任何参数微调均在 `< 2 ms` 内重算完整 24 小时最优轨线。

---

## 本地运行与目录结构

```text
spot-power-market-studio/
├── index.html                        # 纯前端交互工作台（含实时 41 状态 JS DP 引擎 + 百万压测面板）
├── spot_market_dp.py                 # Python 版 41 状态现货市场动态规划核心模块
├── generate_assets.py                # 1M 云分片融合 + 典型日求解与三联分析图生成脚本
├── data/
│   └── spot_megascale_1m.json        # 1,000,000 云端随机场景全量聚合数据与 3 类典型日基准
├── renders/
│   └── spot_market_1m_analysis.png   # 高清百万场景对比与调度三联图
├── LICENSE
└── README.md
```

运行资产重建脚本（需 Python 3.12+、`numpy`、`matplotlib`）：

```bash
python generate_assets.py
```

---

## License

MIT License — 详见 [LICENSE](LICENSE)。
