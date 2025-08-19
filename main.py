import tkinter as tk
from ttkthemes import ThemedTk
from ui import MainApplication

# ==============================================================================
# 主程序入口
# ==============================================================================
if __name__ == '__main__':
    # 使用 ThemedTk 来获取更好的主题样式
    # 可选主题: 'arc', 'equilux', 'plastik', 'radiance', 'scidblue', 'smog', etc.
    try:
        root = ThemedTk(theme="arc")
    except tk.TclError:
        print("ttkthemes未能加载，回退到标准tkinter主题。")
        root = tk.Tk()

    app = MainApplication(root)
    root.mainloop()
