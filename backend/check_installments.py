"""按 v2.4 原型 splitInstallmentCents 的规则，用整数分复算分期，核对合计是否等于合同金额。"""
from decimal import Decimal, ROUND_HALF_UP

RATIOS = {1: [1], 2: [0.5, 0.5], 3: [0.3, 0.4, 0.3], 4: [0.25, 0.25, 0.25, 0.25]}

def split(total_cents, periods):
    ratios = RATIOS[periods]
    if periods == 1:
        return [total_cents]
    yuan = Decimal(total_cents) / 100
    parts, allocated = [], 0
    for r in ratios[:-1]:
        # 原型 Math.round(yuan * ratio) 取整元，再乘 100 转回分
        part = int((yuan * Decimal(str(r))).quantize(Decimal(1), rounding=ROUND_HALF_UP)) * 100
        parts.append(part)
        allocated += part
    parts.append(total_cents - allocated)
    return parts

cases = [(24000000, 2), (24000000, 4), (10000000, 3), (10001, 3), (1000, 3), (33333, 4), (100, 3), (3, 2)]
bad = 0
print("合同金额(元) | 期数 | 各期(元) | 合计(元) | 合计=合同 | 有非正数期")
for total, n in cases:
    parts = split(total, n)
    ok = sum(parts) == total
    nonpos = any(p <= 0 for p in parts)
    bad += (not ok)
    fmt = lambda c: f"{Decimal(c)/100:.2f}"
    print(f"{fmt(total)} | {n} | {'、'.join(fmt(p) for p in parts)} | {fmt(sum(parts))} | {'是' if ok else '否'} | {'是，签约应拒绝' if nonpos else '否'}")
print(f"合计不等于合同的样例数：{bad}")
