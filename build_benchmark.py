"""Build and validate a 45-question stratified Text2SQL evaluation benchmark.

Every question is labeled with:
- id (Q01..Q45)
- difficulty: 'Easy' | 'Medium' | 'Hard'
- task_type: 5 core business-analytics task dimensions
- trap_tags: specific SQL / metric traps tested
- question: natural Chinese business analytics question
- gold_sql: verified SQLite Ground Truth SQL following semantic_layer_spec.md
- review_notes: key auditing points for human QA reviewers
"""

from __future__ import annotations

import json
import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "data", "business_analytics.db")
OUT_PATH = os.path.join(BASE_DIR, "data", "benchmark_45.json")

BENCHMARK = [
    # =========================================================================
    # C1: 基础聚合与业务口径 (Q01 - Q09)
    # =========================================================================
    {
        "id": "Q01",
        "difficulty": "Easy",
        "task_type": "基础聚合与口径",
        "trap_tags": ["is_test过滤", "有效订单口径"],
        "question": "统计2026年上半年（1月至6月）平台真实用户的有效订单总数和总GMV（保留2位小数）。",
        "gold_sql": """
            SELECT
                COUNT(o.order_id) AS valid_order_cnt,
                ROUND(SUM(o.order_amount), 2) AS gmv
            FROM orders o
            JOIN users u ON o.user_id = u.user_id
            WHERE u.is_test = 0
              AND o.order_status IN ('paid', 'completed')
              AND o.order_time >= '2026-01-01' AND o.order_time < '2026-07-01';
        """,
        "review_notes": "必须剔除内部测试账号(is_test=0)，且有效订单仅包含 paid/completed。",
    },
    {
        "id": "Q02",
        "difficulty": "Easy",
        "task_type": "基础聚合与口径",
        "trap_tags": ["is_test过滤", "NULL值处理"],
        "question": "按城市统计真实注册用户数，若城市为空则归类为“未知”，按用户数降序排列。",
        "gold_sql": """
            SELECT
                COALESCE(city, '未知') AS city_name,
                COUNT(user_id) AS user_cnt
            FROM users
            WHERE is_test = 0
            GROUP BY COALESCE(city, '未知')
            ORDER BY user_cnt DESC, city_name ASC;
        """,
        "review_notes": "未剔除测试账号或未用COALESCE处理NULL城市均判错。",
    },
    {
        "id": "Q03",
        "difficulty": "Easy",
        "task_type": "基础聚合与口径",
        "trap_tags": ["is_test过滤", "有效订单口径", "时间截断"],
        "question": "按月份（YYYY-MM）统计2026年1至6月真实用户的月度GMV和有效下单人数，按月份升序输出。",
        "gold_sql": """
            SELECT
                strftime('%Y-%m', o.order_time) AS order_month,
                ROUND(SUM(o.order_amount), 2) AS monthly_gmv,
                COUNT(DISTINCT o.user_id) AS buyer_cnt
            FROM orders o
            JOIN users u ON o.user_id = u.user_id
            WHERE u.is_test = 0
              AND o.order_status IN ('paid', 'completed')
            GROUP BY strftime('%Y-%m', o.order_time)
            ORDER BY order_month ASC;
        """,
        "review_notes": "下单人数必须 COUNT(DISTINCT user_id)，不可 COUNT(user_id)。",
    },
    {
        "id": "Q04",
        "difficulty": "Easy",
        "task_type": "基础聚合与口径",
        "trap_tags": ["is_test过滤", "有效订单口径", "浮点除法"],
        "question": "统计各支付渠道在真实用户有效订单中的订单数、GMV及客单价（均保留2位小数），按GMV降序排列。",
        "gold_sql": """
            SELECT
                o.pay_channel,
                COUNT(o.order_id) AS order_cnt,
                ROUND(SUM(o.order_amount), 2) AS gmv,
                ROUND(SUM(o.order_amount) * 1.0 / COUNT(o.order_id), 2) AS aov
            FROM orders o
            JOIN users u ON o.user_id = u.user_id
            WHERE u.is_test = 0
              AND o.order_status IN ('paid', 'completed')
            GROUP BY o.pay_channel
            ORDER BY gmv DESC;
        """,
        "review_notes": "客单价口径 = GMV / 有效订单数；注意剔除测试账号和无效订单。",
    },
    {
        "id": "Q05",
        "difficulty": "Easy",
        "task_type": "基础聚合与口径",
        "trap_tags": ["is_test过滤", "有效订单口径", "NULL优惠金额"],
        "question": "统计真实用户有效订单的总优惠金额（NULL按0计）以及使用优惠券的订单占比（小数保留4位）。",
        "gold_sql": """
            SELECT
                ROUND(SUM(COALESCE(o.discount_amount, 0)), 2) AS total_discount,
                ROUND(COUNT(o.coupon_code) * 1.0 / COUNT(o.order_id), 4) AS coupon_order_ratio
            FROM orders o
            JOIN users u ON o.user_id = u.user_id
            WHERE u.is_test = 0
              AND o.order_status IN ('paid', 'completed');
        """,
        "review_notes": "COUNT(coupon_code)自动忽略NULL，注意乘以1.0避免SQLite整除截断为0。",
    },
    {
        "id": "Q06",
        "difficulty": "Easy",
        "task_type": "基础聚合与口径",
        "trap_tags": ["有效退款口径", "is_test过滤"],
        "question": "统计真实用户已通过（approved）退款的退款记录数、涉及退款订单数（去重）及总退款金额（保留2位小数）。",
        "gold_sql": """
            SELECT
                COUNT(r.refund_id) AS refund_cnt,
                COUNT(DISTINCT r.order_id) AS refunded_order_cnt,
                ROUND(SUM(r.refund_amount), 2) AS total_refund_amount
            FROM refunds r
            JOIN orders o ON r.order_id = o.order_id
            JOIN users u ON o.user_id = u.user_id
            WHERE u.is_test = 0
              AND o.order_status IN ('paid', 'completed')
              AND r.refund_status = 'approved';
        """,
        "review_notes": "必须限定 refund_status='approved'，且退款订单数必须去重(因存在单笔订单多次部分退款)。",
    },
    {
        "id": "Q07",
        "difficulty": "Easy",
        "task_type": "基础聚合与口径",
        "trap_tags": ["is_test过滤", "有效订单口径"],
        "question": "统计不同会员等级（member_level）真实用户的有效订单GMV和人均消费额（按有有效下单的去重用户数算，保留2位小数），按GMV降序。",
        "gold_sql": """
            SELECT
                u.member_level,
                ROUND(SUM(o.order_amount), 2) AS gmv,
                ROUND(SUM(o.order_amount) * 1.0 / COUNT(DISTINCT o.user_id), 2) AS arpu_buyer
            FROM orders o
            JOIN users u ON o.user_id = u.user_id
            WHERE u.is_test = 0
              AND o.order_status IN ('paid', 'completed')
            GROUP BY u.member_level
            ORDER BY gmv DESC;
        """,
        "review_notes": "人均消费额分母为有有效下单的去重人数 COUNT(DISTINCT o.user_id)。",
    },
    {
        "id": "Q08",
        "difficulty": "Medium",
        "task_type": "基础聚合与口径",
        "trap_tags": ["is_test过滤", "订单状态分布", "浮点除法"],
        "question": "按注册渠道（channel）统计真实用户所有订单的支付转化率（有效订单数 / 总提交订单数，保留4位小数），按转化率降序。",
        "gold_sql": """
            SELECT
                u.channel,
                ROUND(
                    SUM(CASE WHEN o.order_status IN ('paid', 'completed') THEN 1 ELSE 0 END) * 1.0
                    / COUNT(o.order_id),
                    4
                ) AS pay_conversion_rate
            FROM orders o
            JOIN users u ON o.user_id = u.user_id
            WHERE u.is_test = 0
            GROUP BY u.channel
            ORDER BY pay_conversion_rate DESC;
        """,
        "review_notes": "分母是总提交订单数(含pending/cancelled)，分子是paid+completed；常见错把WHERE直接过滤了status导致转化率恒为1。",
    },
    {
        "id": "Q09",
        "difficulty": "Medium",
        "task_type": "基础聚合与口径",
        "trap_tags": ["is_test过滤", "有效订单口径", "优惠券维度"],
        "question": "统计每种优惠券（仅限已使用优惠券的真实用户有效订单）的使用次数、带动GMV及平均每单优惠金额（保留2位小数），按带动GMV降序。",
        "gold_sql": """
            SELECT
                o.coupon_code,
                COUNT(o.order_id) AS use_cnt,
                ROUND(SUM(o.order_amount), 2) AS gmv,
                ROUND(AVG(COALESCE(o.discount_amount, 0)), 2) AS avg_discount
            FROM orders o
            JOIN users u ON o.user_id = u.user_id
            WHERE u.is_test = 0
              AND o.order_status IN ('paid', 'completed')
              AND o.coupon_code IS NOT NULL
            GROUP BY o.coupon_code
            ORDER BY gmv DESC;
        """,
        "review_notes": "必须过滤 coupon_code IS NOT NULL，避免NULL作为单独分组混入。",
    },

    # =========================================================================
    # C2: 多表关联与防膨胀 (Q10 - Q18)
    # =========================================================================
    {
        "id": "Q10",
        "difficulty": "Easy",
        "task_type": "多表关联防膨胀",
        "trap_tags": ["商品明细口径", "is_test过滤", "有效订单口径"],
        "question": "按商品类目（category）统计真实用户有效订单的商品销售总件数和商品明细销售额（SUM(quantity * unit_price)，保留2位小数），按明细销售额降序。",
        "gold_sql": """
            SELECT
                p.category,
                SUM(oi.quantity) AS total_qty,
                ROUND(SUM(oi.quantity * oi.unit_price), 2) AS item_sales
            FROM order_items oi
            JOIN orders o ON oi.order_id = o.order_id
            JOIN users u ON o.user_id = u.user_id
            JOIN products p ON oi.product_id = p.product_id
            WHERE u.is_test = 0
              AND o.order_status IN ('paid', 'completed')
            GROUP BY p.category
            ORDER BY item_sales DESC;
        """,
        "review_notes": "类目维度销售额必须使用明细行的 quantity*unit_price，绝不可 SUM(o.order_amount)。",
    },
    {
        "id": "Q11",
        "difficulty": "Easy",
        "task_type": "多表关联防膨胀",
        "trap_tags": ["商品毛利口径", "is_test过滤", "有效订单口径"],
        "question": "按商品类目统计真实用户有效订单的商品总毛利（SUM((unit_price - cost_price) * quantity)）和毛利率（总毛利 / 商品明细销售额，保留4位小数），按总毛利降序。",
        "gold_sql": """
            SELECT
                p.category,
                ROUND(SUM((oi.unit_price - p.cost_price) * oi.quantity), 2) AS gross_profit,
                ROUND(
                    SUM((oi.unit_price - p.cost_price) * oi.quantity) * 1.0
                    / SUM(oi.unit_price * oi.quantity),
                    4
                ) AS gross_margin
            FROM order_items oi
            JOIN orders o ON oi.order_id = o.order_id
            JOIN users u ON o.user_id = u.user_id
            JOIN products p ON oi.product_id = p.product_id
            WHERE u.is_test = 0
              AND o.order_status IN ('paid', 'completed')
            GROUP BY p.category
            ORDER BY gross_profit DESC;
        """,
        "review_notes": "成本取自 products.cost_price，售价取自成交价 oi.unit_price 而非标价 list_price。",
    },
    {
        "id": "Q12",
        "difficulty": "Medium",
        "task_type": "多表关联防膨胀",
        "trap_tags": ["1:N关联膨胀陷阱", "is_test过滤", "有效订单口径"],
        "question": "统计真实用户有效订单中，各城市（NULL归为“未知”）的GMV（基于orders.order_amount）以及销售商品总件数（基于order_items.quantity），按GMV降序。",
        "gold_sql": """
            WITH item_agg AS (
                SELECT order_id, SUM(quantity) AS order_qty
                FROM order_items
                GROUP BY order_id
            )
            SELECT
                COALESCE(u.city, '未知') AS city_name,
                ROUND(SUM(o.order_amount), 2) AS gmv,
                SUM(ia.order_qty) AS total_qty
            FROM orders o
            JOIN users u ON o.user_id = u.user_id
            JOIN item_agg ia ON o.order_id = ia.order_id
            WHERE u.is_test = 0
              AND o.order_status IN ('paid', 'completed')
            GROUP BY COALESCE(u.city, '未知')
            ORDER BY gmv DESC;
        """,
        "review_notes": "经典1:N膨胀陷阱！若直接 orders JOIN order_items 再 SUM(o.order_amount)，多件订单GMV会被重复累加。",
    },
    {
        "id": "Q13",
        "difficulty": "Medium",
        "task_type": "多表关联防膨胀",
        "trap_tags": ["1:N退款膨胀陷阱", "LEFT JOIN条件位置", "净GMV口径"],
        "question": "计算2026年上半年真实用户的总GMV、已通过退款总额及净GMV（总GMV - 已通过退款总额，均保留2位小数）。",
        "gold_sql": """
            WITH approved_refunds AS (
                SELECT order_id, SUM(refund_amount) AS approved_refund_amt
                FROM refunds
                WHERE refund_status = 'approved'
                GROUP BY order_id
            )
            SELECT
                ROUND(SUM(o.order_amount), 2) AS gmv,
                ROUND(SUM(COALESCE(ar.approved_refund_amt, 0)), 2) AS total_refund,
                ROUND(SUM(o.order_amount) - SUM(COALESCE(ar.approved_refund_amt, 0)), 2) AS net_gmv
            FROM orders o
            JOIN users u ON o.user_id = u.user_id
            LEFT JOIN approved_refunds ar ON o.order_id = ar.order_id
            WHERE u.is_test = 0
              AND o.order_status IN ('paid', 'completed');
        """,
        "review_notes": "双重陷阱：1)单笔订单可能有2条退款记录，直接JOIN会膨胀order_amount；2)若把refund_status='approved'写在WHERE会把LEFT JOIN退化为INNER JOIN。",
    },
    {
        "id": "Q14",
        "difficulty": "Medium",
        "task_type": "多表关联防膨胀",
        "trap_tags": ["LEFT JOIN反连接", "is_test过滤", "有效订单口径"],
        "question": "统计各注册渠道中，注册至今从未产生过任何有效订单（paid/completed）的真实用户人数，按人数降序排列。",
        "gold_sql": """
            SELECT
                u.channel,
                COUNT(u.user_id) AS zero_order_user_cnt
            FROM users u
            LEFT JOIN (
                SELECT DISTINCT user_id
                FROM orders
                WHERE order_status IN ('paid', 'completed')
            ) vo ON u.user_id = vo.user_id
            WHERE u.is_test = 0
              AND vo.user_id IS NULL
            GROUP BY u.channel
            ORDER BY zero_order_user_cnt DESC;
        """,
        "review_notes": "若直接 LEFT JOIN orders 后在 WHERE 写 order_status IN (...) 会漏掉有cancelled订单但无有效订单的用户。",
    },
    {
        "id": "Q15",
        "difficulty": "Medium",
        "task_type": "多表关联防膨胀",
        "trap_tags": ["1:N退款膨胀陷阱", "月度净GMV", "退款率口径"],
        "question": "按订单下单月份（YYYY-MM）统计真实用户的月度GMV、对应订单的已通过退款金额、净GMV及退款金额占比（已通过退款/GMV，保留4位小数），按月份升序。",
        "gold_sql": """
            WITH approved_refunds AS (
                SELECT order_id, SUM(refund_amount) AS refund_amt
                FROM refunds
                WHERE refund_status = 'approved'
                GROUP BY order_id
            )
            SELECT
                strftime('%Y-%m', o.order_time) AS order_month,
                ROUND(SUM(o.order_amount), 2) AS gmv,
                ROUND(SUM(COALESCE(ar.refund_amt, 0)), 2) AS refund_amt,
                ROUND(SUM(o.order_amount) - SUM(COALESCE(ar.refund_amt, 0)), 2) AS net_gmv,
                ROUND(SUM(COALESCE(ar.refund_amt, 0)) * 1.0 / SUM(o.order_amount), 4) AS refund_amt_ratio
            FROM orders o
            JOIN users u ON o.user_id = u.user_id
            LEFT JOIN approved_refunds ar ON o.order_id = ar.order_id
            WHERE u.is_test = 0
              AND o.order_status IN ('paid', 'completed')
            GROUP BY strftime('%Y-%m', o.order_time)
            ORDER BY order_month ASC;
        """,
        "review_notes": "退款表需先按order_id预聚合后再LEFT JOIN，按订单下单月份归集。",
    },
    {
        "id": "Q16",
        "difficulty": "Hard",
        "task_type": "多表关联防膨胀",
        "trap_tags": ["1:N订单商品关联", "去重订单数", "包含特定类目订单GMV"],
        "question": "统计包含“数码”类目商品的真实用户有效订单数量，以及这些订单的整单GMV总和（注意防止一笔订单含多件数码商品导致整单GMV重复计算，保留2位小数）。",
        "gold_sql": """
            WITH digital_orders AS (
                SELECT DISTINCT oi.order_id
                FROM order_items oi
                JOIN products p ON oi.product_id = p.product_id
                WHERE p.category = '数码'
            )
            SELECT
                COUNT(o.order_id) AS digital_order_cnt,
                ROUND(SUM(o.order_amount), 2) AS whole_order_gmv
            FROM orders o
            JOIN users u ON o.user_id = u.user_id
            JOIN digital_orders d ON o.order_id = d.order_id
            WHERE u.is_test = 0
              AND o.order_status IN ('paid', 'completed');
        """,
        "review_notes": "经典防膨胀题：必须先对含数码商品的order_id去重(或EXISTS)，否则一单买2件数码产品会重复加2次order_amount。",
    },
    {
        "id": "Q17",
        "difficulty": "Hard",
        "task_type": "多表关联防膨胀",
        "trap_tags": ["三表防膨胀", "净GMV与件数并列"],
        "question": "按支付渠道统计真实用户有效订单的订单数、商品总件数、总GMV和净GMV（扣除已通过退款，保留2位小数），按净GMV降序。",
        "gold_sql": """
            WITH item_agg AS (
                SELECT order_id, SUM(quantity) AS qty
                FROM order_items
                GROUP BY order_id
            ),
            refund_agg AS (
                SELECT order_id, SUM(refund_amount) AS ref_amt
                FROM refunds
                WHERE refund_status = 'approved'
                GROUP BY order_id
            )
            SELECT
                o.pay_channel,
                COUNT(o.order_id) AS order_cnt,
                SUM(ia.qty) AS total_qty,
                ROUND(SUM(o.order_amount), 2) AS gmv,
                ROUND(SUM(o.order_amount) - SUM(COALESCE(ra.ref_amt, 0)), 2) AS net_gmv
            FROM orders o
            JOIN users u ON o.user_id = u.user_id
            JOIN item_agg ia ON o.order_id = ia.order_id
            LEFT JOIN refund_agg ra ON o.order_id = ra.order_id
            WHERE u.is_test = 0
              AND o.order_status IN ('paid', 'completed')
            GROUP BY o.pay_channel
            ORDER BY net_gmv DESC;
        """,
        "review_notes": "orders同时关联order_items和refunds两张1:N从表，必须分别预聚合再JOIN，否则产生笛卡尔积爆炸。",
    },
    {
        "id": "Q18",
        "difficulty": "Hard",
        "task_type": "多表关联防膨胀",
        "trap_tags": ["未售出商品LEFT JOIN", "ON过滤条件"],
        "question": "列出所有在售（is_active=1）商品中，在2026年6月真实用户有效订单里总销售件数最低的Top 5商品（包含0销量的商品），输出product_id、product_name、category和6月销量，按销量升序、product_id升序。",
        "gold_sql": """
            WITH june_sales AS (
                SELECT oi.product_id, SUM(oi.quantity) AS june_qty
                FROM order_items oi
                JOIN orders o ON oi.order_id = o.order_id
                JOIN users u ON o.user_id = u.user_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
                  AND o.order_time >= '2026-06-01' AND o.order_time < '2026-07-01'
                GROUP BY oi.product_id
            )
            SELECT
                p.product_id,
                p.product_name,
                p.category,
                COALESCE(js.june_qty, 0) AS june_qty
            FROM products p
            LEFT JOIN june_sales js ON p.product_id = js.product_id
            WHERE p.is_active = 1
            ORDER BY june_qty ASC, p.product_id ASC
            LIMIT 5;
        """,
        "review_notes": "若直接LEFT JOIN orders后把6月时间条件写在WHERE里，会把0销量在售商品全过滤掉。",
    },

    # =========================================================================
    # C3: 窗口函数与排名对比 (Q19 - Q27)
    # =========================================================================
    {
        "id": "Q19",
        "difficulty": "Easy",
        "task_type": "窗口函数与排名",
        "trap_tags": ["TopN分组排名", "ROW_NUMBER"],
        "question": "找出每个商品类目下，真实用户有效订单明细销售额（quantity*unit_price）排名前2的商品，输出category、product_name、sales_amount（保留2位小数）和类目内排名，按category升序、排名升序。",
        "gold_sql": """
            WITH prod_sales AS (
                SELECT
                    p.category,
                    p.product_id,
                    p.product_name,
                    ROUND(SUM(oi.quantity * oi.unit_price), 2) AS sales_amount
                FROM order_items oi
                JOIN orders o ON oi.order_id = o.order_id
                JOIN users u ON o.user_id = u.user_id
                JOIN products p ON oi.product_id = p.product_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
                GROUP BY p.category, p.product_id, p.product_name
            ),
            ranked AS (
                SELECT
                    category,
                    product_name,
                    sales_amount,
                    ROW_NUMBER() OVER (PARTITION BY category ORDER BY sales_amount DESC, product_id ASC) AS rn
                FROM prod_sales
            )
            SELECT category, product_name, sales_amount, rn
            FROM ranked
            WHERE rn <= 2
            ORDER BY category ASC, rn ASC;
        """,
        "review_notes": "先按商品聚合销售额，再用 ROW_NUMBER() OVER(PARTITION BY category ORDER BY ...) 取Top 2。",
    },
    {
        "id": "Q20",
        "difficulty": "Medium",
        "task_type": "窗口函数与排名",
        "trap_tags": ["LAG环比增长率", "浮点除法"],
        "question": "计算2026年1至6月真实用户每月GMV及环比增长率（(本月-上月)/上月，保留4位小数，1月为NULL），按月份升序输出。",
        "gold_sql": """
            WITH monthly AS (
                SELECT
                    strftime('%Y-%m', o.order_time) AS order_month,
                    ROUND(SUM(o.order_amount), 2) AS gmv
                FROM orders o
                JOIN users u ON o.user_id = u.user_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
                GROUP BY strftime('%Y-%m', o.order_time)
            )
            SELECT
                order_month,
                gmv,
                ROUND(
                    (gmv - LAG(gmv) OVER (ORDER BY order_month)) * 1.0
                    / LAG(gmv) OVER (ORDER BY order_month),
                    4
                ) AS mom_growth
            FROM monthly
            ORDER BY order_month ASC;
        """,
        "review_notes": "LAG窗口函数按月排序，注意分母除零防护与小数精度。",
    },
    {
        "id": "Q21",
        "difficulty": "Easy",
        "task_type": "窗口函数与排名",
        "trap_tags": ["累计求和窗口", "占比计算"],
        "question": "计算2026年1至6月真实用户的月度GMV及截至当月的累计GMV（均保留2位小数），按月份升序。",
        "gold_sql": """
            WITH monthly AS (
                SELECT
                    strftime('%Y-%m', o.order_time) AS order_month,
                    ROUND(SUM(o.order_amount), 2) AS monthly_gmv
                FROM orders o
                JOIN users u ON o.user_id = u.user_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
                GROUP BY strftime('%Y-%m', o.order_time)
            )
            SELECT
                order_month,
                monthly_gmv,
                ROUND(SUM(monthly_gmv) OVER (ORDER BY order_month ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW), 2) AS cum_gmv
            FROM monthly
            ORDER BY order_month ASC;
        """,
        "review_notes": "先按月聚合，再使用累计窗口求和。",
    },
    {
        "id": "Q22",
        "difficulty": "Medium",
        "task_type": "窗口函数与排名",
        "trap_tags": ["滚动窗口均值", "ROWS BETWEEN"],
        "question": "计算2026年1至6月真实用户每月GMV以及包含当月在内的近3个月滚动平均GMV（不足3个月按实际已有月数均值算，保留2位小数），按月份升序。",
        "gold_sql": """
            WITH monthly AS (
                SELECT
                    strftime('%Y-%m', o.order_time) AS order_month,
                    ROUND(SUM(o.order_amount), 2) AS monthly_gmv
                FROM orders o
                JOIN users u ON o.user_id = u.user_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
                GROUP BY strftime('%Y-%m', o.order_time)
            )
            SELECT
                order_month,
                monthly_gmv,
                ROUND(AVG(monthly_gmv) OVER (ORDER BY order_month ROWS BETWEEN 2 PRECEDING AND CURRENT ROW), 2) AS rolling_3m_avg
            FROM monthly
            ORDER BY order_month ASC;
        """,
        "review_notes": "近3个月滚动平均应使用 ROWS BETWEEN 2 PRECEDING AND CURRENT ROW。",
    },
    {
        "id": "Q23",
        "difficulty": "Medium",
        "task_type": "窗口函数与排名",
        "trap_tags": ["组内占比窗口", "明细销售额"],
        "question": "统计每个商品类目下明细销售额占全平台明细总销售额的比例（保留4位小数），按占比降序输出category、category_sales和sales_share。",
        "gold_sql": """
            WITH cat_sales AS (
                SELECT
                    p.category,
                    ROUND(SUM(oi.quantity * oi.unit_price), 2) AS category_sales
                FROM order_items oi
                JOIN orders o ON oi.order_id = o.order_id
                JOIN users u ON o.user_id = u.user_id
                JOIN products p ON oi.product_id = p.product_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
                GROUP BY p.category
            )
            SELECT
                category,
                category_sales,
                ROUND(category_sales * 1.0 / SUM(category_sales) OVER (), 4) AS sales_share
            FROM cat_sales
            ORDER BY sales_share DESC;
        """,
        "review_notes": "SUM() OVER() 计算全盘总和，注意类目销售额用明细金额。",
    },
    {
        "id": "Q24",
        "difficulty": "Medium",
        "task_type": "窗口函数与排名",
        "trap_tags": ["每渠道Top城市", "NULL城市处理"],
        "question": "找出每个注册渠道（channel）中，真实用户有效订单GMV排名前2的城市（城市为NULL记为“未知”），输出channel、city_name、gmv（保留2位小数）和渠道内排名，按channel升序、排名升序。",
        "gold_sql": """
            WITH ch_city AS (
                SELECT
                    u.channel,
                    COALESCE(u.city, '未知') AS city_name,
                    ROUND(SUM(o.order_amount), 2) AS gmv
                FROM orders o
                JOIN users u ON o.user_id = u.user_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
                GROUP BY u.channel, COALESCE(u.city, '未知')
            ),
            ranked AS (
                SELECT
                    channel,
                    city_name,
                    gmv,
                    ROW_NUMBER() OVER (PARTITION BY channel ORDER BY gmv DESC, city_name ASC) AS rn
                FROM ch_city
            )
            SELECT channel, city_name, gmv, rn
            FROM ranked
            WHERE rn <= 2
            ORDER BY channel ASC, rn ASC;
        """,
        "review_notes": "渠道+城市聚合后按渠道分区排名。",
    },
    {
        "id": "Q25",
        "difficulty": "Hard",
        "task_type": "窗口函数与排名",
        "trap_tags": ["用户首单时间", "窗口函数排序"],
        "question": "统计真实用户中，首笔有效订单金额大于500元的用户人数，以及这些用户上半年总GMV占全平台真实用户总GMV的比例（保留4位小数）。",
        "gold_sql": """
            WITH valid_orders AS (
                SELECT
                    o.user_id,
                    o.order_id,
                    o.order_amount,
                    ROW_NUMBER() OVER (PARTITION BY o.user_id ORDER BY o.order_time ASC, o.order_id ASC) AS rn
                FROM orders o
                JOIN users u ON o.user_id = u.user_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
            ),
            high_first_users AS (
                SELECT user_id
                FROM valid_orders
                WHERE rn = 1 AND order_amount > 500
            )
            SELECT
                COUNT(DISTINCT CASE WHEN h.user_id IS NOT NULL THEN vo.user_id END) AS high_first_user_cnt,
                ROUND(
                    SUM(CASE WHEN h.user_id IS NOT NULL THEN vo.order_amount ELSE 0 END) * 1.0
                    / SUM(vo.order_amount),
                    4
                ) AS gmv_share
            FROM valid_orders vo
            LEFT JOIN high_first_users h ON vo.user_id = h.user_id;
        """,
        "review_notes": "需按order_time ASC定位每个用户的首笔有效订单，再统计这部分用户的全部上半年GMV占比。",
    },
    {
        "id": "Q26",
        "difficulty": "Hard",
        "task_type": "窗口函数与排名",
        "trap_tags": ["头部20%帕累托分析", "NTILE/累计排名"],
        "question": "按真实用户上半年有效订单总GMV从高到低排序，统计消费额排名前10%（按总有效下单人数向上取整或NTILE/行号<=0.1*N：采用 rn <= CEIL/CAST 精准口径：row_number <= (total_buyers * 0.1)）的头部用户数及其贡献GMV占比（保留4位小数）。",
        "gold_sql": """
            WITH user_gmv AS (
                SELECT
                    o.user_id,
                    SUM(o.order_amount) AS total_gmv
                FROM orders o
                JOIN users u ON o.user_id = u.user_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
                GROUP BY o.user_id
            ),
            ranked AS (
                SELECT
                    user_id,
                    total_gmv,
                    ROW_NUMBER() OVER (ORDER BY total_gmv DESC, user_id ASC) AS rn,
                    COUNT(*) OVER () AS total_buyers
                FROM user_gmv
            )
            SELECT
                SUM(CASE WHEN rn <= total_buyers * 0.1 THEN 1 ELSE 0 END) AS top10pct_user_cnt,
                ROUND(
                    SUM(CASE WHEN rn <= total_buyers * 0.1 THEN total_gmv ELSE 0 END) * 1.0
                    / SUM(total_gmv),
                    4
                ) AS top10pct_gmv_share
            FROM ranked;
        """,
        "review_notes": "检验窗口函数与帕累托集中度计算，注意剔除测试用户与无效订单。",
    },
    {
        "id": "Q27",
        "difficulty": "Hard",
        "task_type": "窗口函数与排名",
        "trap_tags": ["月度类目冠军", "双层聚合窗口"],
        "question": "找出2026年1至6月每个月商品明细销售额排名第1的类目，输出order_month、category和该月类目销售额（保留2位小数），按月份升序。",
        "gold_sql": """
            WITH monthly_cat AS (
                SELECT
                    strftime('%Y-%m', o.order_time) AS order_month,
                    p.category,
                    ROUND(SUM(oi.quantity * oi.unit_price), 2) AS cat_sales
                FROM order_items oi
                JOIN orders o ON oi.order_id = o.order_id
                JOIN users u ON o.user_id = u.user_id
                JOIN products p ON oi.product_id = p.product_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
                GROUP BY strftime('%Y-%m', o.order_time), p.category
            ),
            ranked AS (
                SELECT
                    order_month,
                    category,
                    cat_sales,
                    ROW_NUMBER() OVER (PARTITION BY order_month ORDER BY cat_sales DESC, category ASC) AS rn
                FROM monthly_cat
            )
            SELECT order_month, category, cat_sales
            FROM ranked
            WHERE rn = 1
            ORDER BY order_month ASC;
        """,
        "review_notes": "按月+类目先聚合明细销售额，再按月分区取第1名。",
    },

    # =========================================================================
    # C4: 留存复购与用户分层 (Q28 - Q36)
    # =========================================================================
    {
        "id": "Q28",
        "difficulty": "Easy",
        "task_type": "留存复购与分层",
        "trap_tags": ["复购率口径", "is_test过滤"],
        "question": "计算2026年上半年真实用户的整体复购率（有效订单数>=2的用户数 / 有效订单数>=1的用户数，保留4位小数），同时输出复购用户数和总下单用户数。",
        "gold_sql": """
            WITH user_orders AS (
                SELECT
                    o.user_id,
                    COUNT(o.order_id) AS order_cnt
                FROM orders o
                JOIN users u ON o.user_id = u.user_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
                GROUP BY o.user_id
            )
            SELECT
                SUM(CASE WHEN order_cnt >= 2 THEN 1 ELSE 0 END) AS repeat_buyer_cnt,
                COUNT(user_id) AS total_buyer_cnt,
                ROUND(
                    SUM(CASE WHEN order_cnt >= 2 THEN 1 ELSE 0 END) * 1.0 / COUNT(user_id),
                    4
                ) AS repurchase_rate
            FROM user_orders;
        """,
        "review_notes": "复购率分母是有有效下单的去重用户数，而非全量注册用户数。",
    },
    {
        "id": "Q29",
        "difficulty": "Easy",
        "task_type": "留存复购与分层",
        "trap_tags": ["注册转下单率", "LEFT JOIN去重"],
        "question": "按会员等级（member_level）统计真实注册用户的下单转化率（有有效订单的真实用户数 / 该等级总真实注册用户数，保留4位小数），按转化率降序。",
        "gold_sql": """
            WITH active_buyers AS (
                SELECT DISTINCT user_id
                FROM orders
                WHERE order_status IN ('paid', 'completed')
            )
            SELECT
                u.member_level,
                ROUND(COUNT(ab.user_id) * 1.0 / COUNT(u.user_id), 4) AS buy_conversion_rate
            FROM users u
            LEFT JOIN active_buyers ab ON u.user_id = ab.user_id
            WHERE u.is_test = 0
            GROUP BY u.member_level
            ORDER BY buy_conversion_rate DESC;
        """,
        "review_notes": "分母是全量真实注册用户，必须以 users 为主表 LEFT JOIN 有效下单用户。",
    },
    {
        "id": "Q30",
        "difficulty": "Medium",
        "task_type": "留存复购与分层",
        "trap_tags": ["渠道复购率", "双层聚合"],
        "question": "按注册渠道（channel）统计真实用户的复购率（该渠道有效订单数>=2的用户数 / 该渠道有有效订单的用户数，保留4位小数），按复购率降序。",
        "gold_sql": """
            WITH user_orders AS (
                SELECT
                    u.channel,
                    o.user_id,
                    COUNT(o.order_id) AS order_cnt
                FROM orders o
                JOIN users u ON o.user_id = u.user_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
                GROUP BY u.channel, o.user_id
            )
            SELECT
                channel,
                ROUND(SUM(CASE WHEN order_cnt >= 2 THEN 1 ELSE 0 END) * 1.0 / COUNT(user_id), 4) AS repurchase_rate
            FROM user_orders
            GROUP BY channel
            ORDER BY repurchase_rate DESC;
        """,
        "review_notes": "先按 channel+user_id 聚合出每人的有效单量，再按 channel 计算复购率。",
    },
    {
        "id": "Q31",
        "difficulty": "Medium",
        "task_type": "留存复购与分层",
        "trap_tags": ["用户消费分层", "CASE WHEN分箱"],
        "question": "按真实用户上半年有效订单累计GMV将有下单的用户分为3档：高价值(>=3000元)、中价值(1000至3000元不含3000)、低价值(<1000元)，统计各档用户数和GMV总和（保留2位小数），按GMV降序。",
        "gold_sql": """
            WITH user_gmv AS (
                SELECT
                    o.user_id,
                    SUM(o.order_amount) AS user_total_gmv
                FROM orders o
                JOIN users u ON o.user_id = u.user_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
                GROUP BY o.user_id
            )
            SELECT
                CASE
                    WHEN user_total_gmv >= 3000 THEN '高价值'
                    WHEN user_total_gmv >= 1000 THEN '中价值'
                    ELSE '低价值'
                END AS value_tier,
                COUNT(user_id) AS user_cnt,
                ROUND(SUM(user_total_gmv), 2) AS tier_gmv
            FROM user_gmv
            GROUP BY value_tier
            ORDER BY tier_gmv DESC;
        """,
        "review_notes": "必须先按用户聚合总GMV，再做CASE WHEN分层，不可按单笔订单金额分层。",
    },
    {
        "id": "Q32",
        "difficulty": "Hard",
        "task_type": "留存复购与分层",
        "trap_tags": ["次月留存率", "Cohort口径"],
        "question": "计算2026年1月有有效下单的真实用户，在2026年2月仍产生有效订单的次月留存人数和次月留存率（保留4位小数）。",
        "gold_sql": """
            WITH jan_buyers AS (
                SELECT DISTINCT o.user_id
                FROM orders o
                JOIN users u ON o.user_id = u.user_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
                  AND strftime('%Y-%m', o.order_time) = '2026-01'
            ),
            feb_buyers AS (
                SELECT DISTINCT o.user_id
                FROM orders o
                JOIN users u ON o.user_id = u.user_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
                  AND strftime('%Y-%m', o.order_time) = '2026-02'
            )
            SELECT
                COUNT(f.user_id) AS feb_retained_cnt,
                ROUND(COUNT(f.user_id) * 1.0 / COUNT(j.user_id), 4) AS m1_retention_rate
            FROM jan_buyers j
            LEFT JOIN feb_buyers f ON j.user_id = f.user_id;
        """,
        "review_notes": "1月活跃下单用户作为基数，LEFT JOIN 2月活跃下单用户计算次月留存。",
    },
    {
        "id": "Q33",
        "difficulty": "Hard",
        "task_type": "留存复购与分层",
        "trap_tags": ["首复购间隔天数", "julianday", "ROW_NUMBER"],
        "question": "针对至少有2笔有效订单的真实用户，计算他们第1笔有效订单与第2笔有效订单之间的平均间隔天数（使用julianday精确相减，结果保留2位小数）。",
        "gold_sql": """
            WITH ranked_orders AS (
                SELECT
                    o.user_id,
                    o.order_time,
                    ROW_NUMBER() OVER (PARTITION BY o.user_id ORDER BY o.order_time ASC, o.order_id ASC) AS rn
                FROM orders o
                JOIN users u ON o.user_id = u.user_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
            ),
            first_second AS (
                SELECT
                    r1.user_id,
                    julianday(r2.order_time) - julianday(r1.order_time) AS gap_days
                FROM ranked_orders r1
                JOIN ranked_orders r2
                  ON r1.user_id = r2.user_id AND r1.rn = 1 AND r2.rn = 2
            )
            SELECT
                ROUND(AVG(gap_days), 2) AS avg_gap_days
            FROM first_second;
        """,
        "review_notes": "需按 user_id 排序取 rn=1 和 rn=2 做自关联，计算第2单减第1单的天数均值。",
    },
    {
        "id": "Q34",
        "difficulty": "Hard",
        "task_type": "留存复购与分层",
        "trap_tags": ["新老客拆分", "首单月份判定"],
        "question": "按月份（2026-01至2026-06）拆分真实用户的月度新客GMV（当月即为其上半年首笔有效订单所在月）与老客GMV（当月晚于其首单月），输出order_month、new_buyer_gmv、old_buyer_gmv（保留2位小数），按月份升序。",
        "gold_sql": """
            WITH valid_orders AS (
                SELECT
                    o.user_id,
                    strftime('%Y-%m', o.order_time) AS order_month,
                    o.order_amount
                FROM orders o
                JOIN users u ON o.user_id = u.user_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
            ),
            first_month AS (
                SELECT user_id, MIN(order_month) AS first_order_month
                FROM valid_orders
                GROUP BY user_id
            )
            SELECT
                vo.order_month,
                ROUND(SUM(CASE WHEN vo.order_month = fm.first_order_month THEN vo.order_amount ELSE 0 END), 2) AS new_buyer_gmv,
                ROUND(SUM(CASE WHEN vo.order_month > fm.first_order_month THEN vo.order_amount ELSE 0 END), 2) AS old_buyer_gmv
            FROM valid_orders vo
            JOIN first_month fm ON vo.user_id = fm.user_id
            GROUP BY vo.order_month
            ORDER BY vo.order_month ASC;
        """,
        "review_notes": "经典新老客拆解口径：先求每个用户的MIN(order_month)，再按月分新老客汇总。",
    },
    {
        "id": "Q35",
        "difficulty": "Hard",
        "task_type": "留存复购与分层",
        "trap_tags": ["连续活跃月份", "LAG日期连续性"],
        "question": "统计2026年上半年中，至少连续3个自然月均有有效订单的真实用户人数。",
        "gold_sql": """
            WITH user_months AS (
                SELECT DISTINCT
                    o.user_id,
                    CAST(strftime('%m', o.order_time) AS INTEGER) AS m_num
                FROM orders o
                JOIN users u ON o.user_id = u.user_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
            ),
            grouped AS (
                SELECT
                    user_id,
                    m_num - ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY m_num) AS grp
                FROM user_months
            ),
            streaks AS (
                SELECT user_id, grp, COUNT(*) AS consecutive_months
                FROM grouped
                GROUP BY user_id, grp
            )
            SELECT COUNT(DISTINCT user_id) AS streak_3m_user_cnt
            FROM streaks
            WHERE consecutive_months >= 3;
        """,
        "review_notes": "经典连续登录/连续下单题：必须先按 user_id + month 去重，再用 month - ROW_NUMBER() 分组求连续段长度。",
    },
    {
        "id": "Q36",
        "difficulty": "Hard",
        "task_type": "留存复购与分层",
        "trap_tags": ["首月获客Cohort留存矩阵", "多月留存"],
        "question": "针对2026年1至5月每个首单月（用户上半年首次有效下单所在月份）的新客，统计各首单月的新客人数及次月留存率（在首单月+1个月有有效下单的新客占比，保留4位小数），按首单月升序。",
        "gold_sql": """
            WITH user_months AS (
                SELECT DISTINCT
                    o.user_id,
                    CAST(strftime('%m', o.order_time) AS INTEGER) AS m_num,
                    strftime('%Y-%m', o.order_time) AS ym
                FROM orders o
                JOIN users u ON o.user_id = u.user_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
            ),
            cohort AS (
                SELECT user_id, MIN(m_num) AS first_m, MIN(ym) AS first_ym
                FROM user_months
                GROUP BY user_id
                HAVING MIN(m_num) BETWEEN 1 AND 5
            )
            SELECT
                c.first_ym AS cohort_month,
                COUNT(c.user_id) AS new_user_cnt,
                ROUND(COUNT(um.user_id) * 1.0 / COUNT(c.user_id), 4) AS next_month_retention
            FROM cohort c
            LEFT JOIN user_months um
              ON c.user_id = um.user_id AND um.m_num = c.first_m + 1
            GROUP BY c.first_ym
            ORDER BY c.first_ym ASC;
        """,
        "review_notes": "Cohort次月留存：以首单月新客为分母，匹配 m_num = first_m + 1 的活跃记录。",
    },

    # =========================================================================
    # C5: 边界条件与复合分析 (Q37 - Q45)
    # =========================================================================
    {
        "id": "Q37",
        "difficulty": "Easy",
        "task_type": "边界条件与复合分析",
        "trap_tags": ["退款原因占比", "有效退款口径"],
        "question": "按退款原因（refund_reason）统计真实用户已通过（approved）退款的笔数、退款总金额（保留2位小数）及金额占比（保留4位小数），按退款金额降序。",
        "gold_sql": """
            WITH reason_agg AS (
                SELECT
                    r.refund_reason,
                    COUNT(r.refund_id) AS refund_cnt,
                    ROUND(SUM(r.refund_amount), 2) AS refund_amt
                FROM refunds r
                JOIN orders o ON r.order_id = o.order_id
                JOIN users u ON o.user_id = u.user_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
                  AND r.refund_status = 'approved'
                GROUP BY r.refund_reason
            )
            SELECT
                refund_reason,
                refund_cnt,
                refund_amt,
                ROUND(refund_amt * 1.0 / SUM(refund_amt) OVER (), 4) AS amt_share
            FROM reason_agg
            ORDER BY refund_amt DESC;
        """,
        "review_notes": "需限定真实用户、有效订单及approved退款。",
    },
    {
        "id": "Q38",
        "difficulty": "Easy",
        "task_type": "边界条件与复合分析",
        "trap_tags": ["下架商品历史销量", "is_active过滤"],
        "question": "统计已下架商品（is_active=0）在2026年上半年真实用户有效订单中的总销售件数和明细销售额（保留2位小数）。",
        "gold_sql": """
            SELECT
                SUM(oi.quantity) AS offshelf_qty,
                ROUND(SUM(oi.quantity * oi.unit_price), 2) AS offshelf_sales
            FROM order_items oi
            JOIN orders o ON oi.order_id = o.order_id
            JOIN users u ON o.user_id = u.user_id
            JOIN products p ON oi.product_id = p.product_id
            WHERE u.is_test = 0
              AND o.order_status IN ('paid', 'completed')
              AND p.is_active = 0;
        """,
        "review_notes": "审题要点：筛选 is_active=0 且剔除测试用户和无效订单。",
    },
    {
        "id": "Q39",
        "difficulty": "Easy",
        "task_type": "边界条件与复合分析",
        "trap_tags": ["单均件数", "单均品类数"],
        "question": "统计2026年上半年真实用户有效订单的平均每单商品总件数和平均每单包含的不同商品类目数（均保留2位小数）。",
        "gold_sql": """
            WITH order_stats AS (
                SELECT
                    o.order_id,
                    SUM(oi.quantity) AS item_qty,
                    COUNT(DISTINCT p.category) AS distinct_cat_cnt
                FROM orders o
                JOIN users u ON o.user_id = u.user_id
                JOIN order_items oi ON o.order_id = oi.order_id
                JOIN products p ON oi.product_id = p.product_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
                GROUP BY o.order_id
            )
            SELECT
                ROUND(AVG(item_qty), 2) AS avg_qty_per_order,
                ROUND(AVG(distinct_cat_cnt), 2) AS avg_cat_per_order
            FROM order_stats;
        """,
        "review_notes": "先按order_id汇总每单件数和去重类目数，再对外求AVG。",
    },
    {
        "id": "Q40",
        "difficulty": "Medium",
        "task_type": "边界条件与复合分析",
        "trap_tags": ["跨类目复购", "HAVING集合交集"],
        "question": "统计2026年上半年同时购买过“数码”和“美妆”两个类目商品（基于真实用户有效订单）的去重用户数。",
        "gold_sql": """
            SELECT COUNT(*) AS cross_cat_user_cnt
            FROM (
                SELECT o.user_id
                FROM orders o
                JOIN users u ON o.user_id = u.user_id
                JOIN order_items oi ON o.order_id = oi.order_id
                JOIN products p ON oi.product_id = p.product_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
                  AND p.category IN ('数码', '美妆')
                GROUP BY o.user_id
                HAVING COUNT(DISTINCT p.category) = 2
            );
        """,
        "review_notes": "必须用 HAVING COUNT(DISTINCT p.category) = 2，常见错误写成 p.category='数码' AND p.category='美妆'(永假)。",
    },
    {
        "id": "Q41",
        "difficulty": "Medium",
        "task_type": "边界条件与复合分析",
        "trap_tags": ["多次退款订单识别", "HAVING计数"],
        "question": "统计真实用户有效订单中，发生过2次及以上已通过（approved）退款记录的订单数量，以及这些订单的已通过退款总金额（保留2位小数）。",
        "gold_sql": """
            WITH multi_ref_orders AS (
                SELECT
                    r.order_id,
                    COUNT(r.refund_id) AS approved_cnt,
                    SUM(r.refund_amount) AS order_ref_amt
                FROM refunds r
                JOIN orders o ON r.order_id = o.order_id
                JOIN users u ON o.user_id = u.user_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
                  AND r.refund_status = 'approved'
                GROUP BY r.order_id
                HAVING COUNT(r.refund_id) >= 2
            )
            SELECT
                COUNT(order_id) AS multi_refund_order_cnt,
                ROUND(SUM(order_ref_amt), 2) AS total_refund_amt
            FROM multi_ref_orders;
        """,
        "review_notes": "需按 order_id 聚合 approved 退款次数 >= 2。",
    },
    {
        "id": "Q42",
        "difficulty": "Medium",
        "task_type": "边界条件与复合分析",
        "trap_tags": ["全额退款vs部分退款", "浮点精度容差"],
        "question": "针对存在已通过退款的真实用户有效订单，按单笔订单累计已通过退款金额与订单实付金额（order_amount）对比，分别统计“全额退款”（累计退款>=order_amount-0.01）和“部分退款”的订单数，输出refund_type和order_cnt。",
        "gold_sql": """
            WITH order_ref AS (
                SELECT
                    o.order_id,
                    o.order_amount,
                    SUM(r.refund_amount) AS total_approved_ref
                FROM refunds r
                JOIN orders o ON r.order_id = o.order_id
                JOIN users u ON o.user_id = u.user_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
                  AND r.refund_status = 'approved'
                GROUP BY o.order_id, o.order_amount
            )
            SELECT
                CASE
                    WHEN total_approved_ref >= order_amount - 0.01 THEN '全额退款'
                    ELSE '部分退款'
                END AS refund_type,
                COUNT(order_id) AS order_cnt
            FROM order_ref
            GROUP BY refund_type
            ORDER BY order_cnt DESC;
        """,
        "review_notes": "必须先按order_id汇总该订单的多笔部分退款，再与order_amount对比。",
    },
    {
        "id": "Q43",
        "difficulty": "Medium",
        "task_type": "边界条件与复合分析",
        "trap_tags": ["用券vs不用券对比", "NULL分组"],
        "question": "对比真实用户有效订单中“使用优惠券”与“未使用优惠券”两类订单的订单数、客单价（保留2位小数）及订单退款率（有approved退款的去重订单数 / 该类有效订单数，保留4位小数）。",
        "gold_sql": """
            WITH refunded_orders AS (
                SELECT DISTINCT order_id
                FROM refunds
                WHERE refund_status = 'approved'
            )
            SELECT
                CASE WHEN o.coupon_code IS NOT NULL THEN '使用优惠券' ELSE '未使用优惠券' END AS coupon_flag,
                COUNT(o.order_id) AS order_cnt,
                ROUND(AVG(o.order_amount), 2) AS aov,
                ROUND(COUNT(ro.order_id) * 1.0 / COUNT(o.order_id), 4) AS order_refund_rate
            FROM orders o
            JOIN users u ON o.user_id = u.user_id
            LEFT JOIN refunded_orders ro ON o.order_id = ro.order_id
            WHERE u.is_test = 0
              AND o.order_status IN ('paid', 'completed')
            GROUP BY coupon_flag
            ORDER BY coupon_flag;
        """,
        "review_notes": "refunded_orders必须先按order_id去重，否则一单2次退款会抬高订单数和退款率。",
    },
    {
        "id": "Q44",
        "difficulty": "Hard",
        "task_type": "边界条件与复合分析",
        "trap_tags": ["退款响应时效", "julianday", "中位数/分场景均值"],
        "question": "按退款状态（refund_status）统计真实用户有效订单的退款记录数，以及退款申请时间距离下单时间的平均间隔天数（julianday相减，保留2位小数），按记录数降序。",
        "gold_sql": """
            SELECT
                r.refund_status,
                COUNT(r.refund_id) AS refund_cnt,
                ROUND(AVG(julianday(r.refund_time) - julianday(o.order_time)), 2) AS avg_days_after_order
            FROM refunds r
            JOIN orders o ON r.order_id = o.order_id
            JOIN users u ON o.user_id = u.user_id
            WHERE u.is_test = 0
              AND o.order_status IN ('paid', 'completed')
            GROUP BY r.refund_status
            ORDER BY refund_cnt DESC;
        """,
        "review_notes": "审题要点：本题要求按所有refund_status分组，不可强行过滤只看approved。",
    },
    {
        "id": "Q45",
        "difficulty": "Hard",
        "task_type": "边界条件与复合分析",
        "trap_tags": ["类目订单退款率", "多表去重防膨胀"],
        "question": "按商品类目统计真实用户有效订单的“含该类目订单退款率”（包含该类目商品且发生过approved退款的去重订单数 / 包含该类目商品的去重有效订单数，保留4位小数），按退款率降序。",
        "gold_sql": """
            WITH cat_orders AS (
                SELECT DISTINCT
                    p.category,
                    o.order_id
                FROM order_items oi
                JOIN products p ON oi.product_id = p.product_id
                JOIN orders o ON oi.order_id = o.order_id
                JOIN users u ON o.user_id = u.user_id
                WHERE u.is_test = 0
                  AND o.order_status IN ('paid', 'completed')
            ),
            approved_ref_orders AS (
                SELECT DISTINCT order_id
                FROM refunds
                WHERE refund_status = 'approved'
            )
            SELECT
                co.category,
                ROUND(COUNT(ar.order_id) * 1.0 / COUNT(co.order_id), 4) AS cat_order_refund_rate
            FROM cat_orders co
            LEFT JOIN approved_ref_orders ar ON co.order_id = ar.order_id
            GROUP BY co.category
            ORDER BY cat_order_refund_rate DESC;
        """,
        "review_notes": "经典双边去重题：一单可能含同品类多件商品且可能有多笔退款，必须双边先去重到 (category, order_id) 和 (order_id)。",
    },
]


def main() -> None:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    diff_counts = {}
    type_counts = {}
    failed = []

    for item in BENCHMARK:
        item["gold_sql"] = "\n".join(line.rstrip() for line in item["gold_sql"].strip().splitlines())
        diff_counts[item["difficulty"]] = diff_counts.get(item["difficulty"], 0) + 1
        type_counts[item["task_type"]] = type_counts.get(item["task_type"], 0) + 1
        try:
            rows = cur.execute(item["gold_sql"]).fetchall()
            if not rows:
                failed.append((item["id"], "Empty result set"))
        except Exception as exc:
            failed.append((item["id"], str(exc)))

    conn.close()

    if failed:
        print("VALIDATION FAILED:")
        for qid, err in failed:
            print(f"  {qid}: {err}")
        raise SystemExit(1)

    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(BENCHMARK, f, ensure_ascii=False, indent=2)

    print(f"Successfully validated & wrote {len(BENCHMARK)} benchmark items to: {OUT_PATH}")
    print("Difficulty distribution:", diff_counts)
    print("Task type distribution :", type_counts)


if __name__ == "__main__":
    main()
