-- 在 crm.db（v2.4 样例数据）上执行
.headers on
.mode column
SELECT '客户' AS 表, COUNT(*) AS 行数 FROM customers
UNION ALL SELECT '联系人', COUNT(*) FROM contacts
UNION ALL SELECT '商机', COUNT(*) FROM opportunities
UNION ALL SELECT '事线', COUNT(*) FROM events
UNION ALL SELECT '评论', COUNT(*) FROM event_comments
UNION ALL SELECT '待办', COUNT(*) FROM tasks
UNION ALL SELECT '成员', COUNT(*) FROM members;

SELECT id, customer_id, line, stage, days, amount_cents, paid_cents, contract_total_cents FROM opportunities ORDER BY list_pos;

SELECT id, customer_id, type, date, time, array_pos FROM events ORDER BY array_pos LIMIT 6;

SELECT id, customer_id, type, date, time FROM events ORDER BY date || ' ' || time DESC, array_pos ASC LIMIT 12;
