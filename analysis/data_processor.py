import pandas as pd
import numpy as np
from sklearn.preprocessing import StandardScaler

class DataProcessor:
    def clean_data(self, df):
        # 数据清洗：去除缺失值、异常值
        df = df.dropna()
        df = df[df['close'] > 0]  # 假设有close列
        return df

    def feature_engineering(self, df):
        # 特征工程：计算移动平均、波动率等
        df['ma5'] = df['close'].rolling(window=5).mean()
        df['ma20'] = df['close'].rolling(window=20).mean()
        df['volatility'] = df['close'].pct_change().rolling(window=20).std()
        return df

    def store_data(self, df, filename):
        # 数据存储到CSV
        df.to_csv(filename, index=False)