import matplotlib.pyplot as plt
import pandas as pd

class ReportGenerator:
    def generate_report(self, df, filename='report.txt'):
        # 生成文本报告
        with open(filename, 'w') as f:
            f.write("股票分析报告\n")
            f.write(f"数据行数: {len(df)}\n")
            f.write(f"平均收盘价: {df['close'].mean()}\n")
            # 添加更多指标

    def alert_system(self, df):
        # 简单预警：如果价格下跌超过5%
        latest_return = df['close'].pct_change().iloc[-1]
        if latest_return < -0.05:
            print("预警：股价下跌超过5%")

    def visualization_dashboard(self, df):
        # 可视化：绘制收盘价图
        plt.figure(figsize=(10, 5))
        plt.plot(df['close'])
        plt.title('Stock Price')
        plt.xlabel('Date')
        plt.ylabel('Price')
        plt.savefig('dashboard.png')
        plt.show()