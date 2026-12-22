-- 清理 0004_sync.sql 为重建 model / tr / tr_sec 留下的旧表留底。
-- 只删除这三张留底表，重映射后的业务表不受影响。
DROP TABLE IF EXISTS _old_model_0004;
DROP TABLE IF EXISTS _old_tr_0004;
DROP TABLE IF EXISTS _old_tr_sec_0004;
