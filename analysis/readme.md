# 自动化股票分析系统

这是一个基于Python的自动化股票分析系统，按照分层架构设计。

## 架构

- 数据获取层：使用Tushare和AkShare获取行情、财务、新闻和研究报告数据。
- 数据处理层：清洗数据、特征工程和存储。
- 分析引擎层：技术分析、基本面分析、量化分析和AI模型分析。
- 报告输出层：自动报告、预警系统和可视化仪表盘。

## 安装依赖

运行 `pip install -r requirements.txt`

## 使用方法

1. 设置Tushare token在main.py中。
2. 运行 `python main.py`

## 故障排除

- 确保网络连接正常以获取数据。
- 检查API限制和token有效性。
- 如果可视化失败，确保matplotlib后端正确。