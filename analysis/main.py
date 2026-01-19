from data_fetcher import DataFetcher
from data_processor import DataProcessor
from analysis_engine import AnalysisEngine
from report_generator import ReportGenerator

def main():
    # 示例使用
    fetcher = DataFetcher(tushare_token='your_token_here')  # 需要设置token
    processor = DataProcessor()
    analyzer = AnalysisEngine()
    reporter = ReportGenerator()

    # 获取数据
    market_data = fetcher.fetch_market_data('000001.SZ', '20230101', '20231231')
    financial_data = fetcher.fetch_financial_data('000001.SZ')
    news = fetcher.fetch_news_sentiment('股票')
    reports = fetcher.fetch_research_reports('000001')

    # 处理数据
    cleaned_data = processor.clean_data(market_data)
    featured_data = processor.feature_engineering(cleaned_data)
    processor.store_data(featured_data, 'processed_data.csv')

    # 分析
    tech_analyzed = analyzer.technical_analysis(featured_data)
    fund_analyzed = analyzer.fundamental_analysis(financial_data)
    quant_analyzed = analyzer.quantitative_analysis(featured_data)
    ai_analyzed = analyzer.ai_model_analysis(featured_data)

    # 生成报告
    reporter.generate_report(tech_analyzed)
    reporter.alert_system(tech_analyzed)
    reporter.visualization_dashboard(tech_analyzed)

if __name__ == "__main__":
    main()