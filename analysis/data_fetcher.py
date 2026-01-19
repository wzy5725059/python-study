import tushare as ts
import akshare as ak
import pandas as pd
import requests
from bs4 import BeautifulSoup
import time

class DataFetcher:
    def __init__(self, tushare_token=None):
        if tushare_token:
            ts.set_token(tushare_token)
        self.pro = ts.pro_api()

    def fetch_market_data(self, symbol, start_date, end_date):
        # 使用Tushare获取行情数据
        df = self.pro.daily(ts_code=symbol, start_date=start_date, end_date=end_date)
        return df

    def fetch_financial_data(self, symbol):
        # 获取财务数据，如利润表
        df = self.pro.income(ts_code=symbol, period='20231231')
        return df

    def fetch_news_sentiment(self, keyword, pages=1):
        # 简单新闻获取，使用requests和bs4模拟
        news_list = []
        for page in range(1, pages+1):
            url = f"https://search.sina.com.cn/?q={keyword}&page={page}"
            response = requests.get(url)
            soup = BeautifulSoup(response.text, 'html.parser')
            titles = soup.find_all('h2', class_='news-title')
            for title in titles:
                news_list.append(title.text.strip())
            time.sleep(1)  # 避免频繁请求
        return news_list

    def fetch_research_reports(self, symbol):
        # 模拟获取研究报告，使用akshare
        df = ak.stock_research_report_em(symbol=symbol)
        return df