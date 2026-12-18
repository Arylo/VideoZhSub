# 缓存指纹随配置变化失效

缓存指纹在 `modelhub/fingerprint.py`：改了引擎选择、适配器的 prompt/options、融合策略都会让旧缓存失效（这是预期行为）。
