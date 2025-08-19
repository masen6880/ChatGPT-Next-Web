import tkinter as tk
from tkinter import ttk, filedialog, simpledialog, messagebox
import os
import json
import time
import threading
import traceback
import cv2
import numpy as np
import platform
import keyboard
import mss
from PIL import Image, ImageTk, ImageDraw, ImageFont

# Conditional import for Windows-specific libraries
IS_WINDOWS = platform.system() == "Windows"
if IS_WINDOWS:
    try:
        import win32gui
    except ImportError:
        print("警告: pywin32 未安装, '选择游戏窗口' 功能将不可用。")
        win32gui = None
else:
    win32gui = None

from models import ActorRepository, Actor, Script, ScriptNode
from director import StageDirector
from nodes import NODE_TYPES, OnTickNode, QueryActorsNode, PressKeyNode, HoldKeyNode, ReleaseKeyNode, BranchNode, SequenceNode, DistanceNode, CompareNode, WaitNode, MoveMouseNode, MouseClickNode, TypeTextNode, GetActorInfoNode, GetCoordinateValueNode

# ==============================================================================
# 视图层 (View)
# ==============================================================================
class MainApplication(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, padding=10)
        self.master = master
        self.master.title("视觉剧本引擎 v2.6 - 专业渲染管线")
        self.master.geometry("1600x900")
        self.master.protocol("WM_DELETE_WINDOW", self.on_closing)

        self.repo = ActorRepository()
        self.director = StageDirector(self)

        self.photo_image = None
        self.selected_actor_id = None
        self.player_actor_id = None
        self.DRAG_THRESHOLD_SQUARED = 25 # 5*5
        # --- 【全新 v2.6】画布状态变量 ---
        self.canvas_scale = 1.0
        self.canvas_offset_x = 0
        self.canvas_offset_y = 0
        self.interaction_state = 'IDLE' # IDLE, PANNING, DRAGGING_NODE, WIRING
        self.drag_data = {} # 一个统一的拖动数据字典
        self.selected_node_id = None

        self.is_map_editing = False

        # Attempt to find the font file in common system locations if not found locally
        font_locations = [
            "msyh.ttc",
            "C:/Windows/Fonts/msyh.ttc",
            "/usr/share/fonts/windows/msyh.ttc"
        ]
        self.font_path = next((path for path in font_locations if os.path.exists(path)), None)
        if not self.font_path:
             print("警告: 未找到字体文件 'msyh.ttc'。中文显示可能不正常。")

        self.create_styles()
        self.create_widgets()
        self.update_gui_display()

    def create_styles(self): self.style = ttk.Style(); self.style.theme_use('clam')
    def create_widgets(self):
        self.pack(fill=tk.BOTH, expand=True)
        self.grid_columnconfigure(0, weight=2, minsize=300)
        self.grid_columnconfigure(1, weight=5)
        self.grid_columnconfigure(2, weight=3, minsize=350)
        self.grid_rowconfigure(0, weight=1)

        # --- 左侧面板现在包含 演员库 和 日志 ---
        left_panel = ttk.Frame(self)
        left_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        left_panel.grid_rowconfigure(0, weight=1) # 演员库占主要空间
        left_panel.grid_rowconfigure(1, weight=1) # 日志占次要空间
        left_panel.grid_columnconfigure(0, weight=1)

        self.create_actor_panel(left_panel) # 将父容器传进去
        self.create_log_panel(left_panel)   # 【新增】

        # --- 中间和右侧面板保持不变 ---
        self.create_vision_panel()
        self.create_script_panel()

    def create_actor_panel(self, parent_frame):
        panel = ttk.Labelframe(parent_frame, text="演员库", padding=10)
        panel.grid(row=0, column=0, sticky="nsew")
        panel.grid_rowconfigure(1, weight=1); panel.grid_columnconfigure(0, weight=1)

        toolbar = ttk.Frame(panel); toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ttk.Button(toolbar, text="新建演员", command=self.add_new_actor).pack(side=tk.LEFT)

        self.actor_tree = ttk.Treeview(panel, selectmode="browse")
        self.actor_tree.grid(row=1, column=0, sticky="nsew")
        self.actor_tree.bind("<<TreeviewSelect>>", self.on_actor_select)

        self.actor_context_menu = tk.Menu(self.actor_tree, tearoff=0)
        self.actor_context_menu.add_command(label="设为主角", command=self.set_as_player)
        self.actor_context_menu.add_separator()
        self.actor_context_menu.add_command(label="重命名", command=self.rename_selected_actor)
        self.actor_context_menu.add_command(label="删除", command=self.delete_selected_actor)
        self.actor_tree.bind("<Button-3>", self.show_actor_context_menu)
        self.actor_tree.bind("<Double-1>", self.open_actor_editor)

        self.refresh_actor_tree()

    def create_vision_panel(self):
        panel = ttk.Labelframe(self, text="上帝之眼", padding=10)
        panel.grid(row=0, column=1, sticky="nsew")
        panel.grid_rowconfigure(1, weight=1); panel.grid_columnconfigure(0, weight=1)

        # --- 工具栏 ---
        toolbar = ttk.Frame(panel)
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 5))

        # AI控制
        self.btn_select_window = ttk.Button(toolbar, text="选择游戏窗口(F12)", command=self.select_game_window)
        self.btn_select_window.pack(side=tk.LEFT, padx=(0,5))
        self.btn_director_start = ttk.Button(toolbar, text="开拍!", command=self.director.start, state=tk.DISABLED)
        self.btn_director_start.pack(side=tk.LEFT, padx=(0,5))
        self.btn_director_stop = ttk.Button(toolbar, text="停机!", command=self.director.stop, state=tk.DISABLED)
        self.btn_director_stop.pack(side=tk.LEFT)

        ttk.Separator(toolbar, orient='vertical').pack(side=tk.LEFT, padx=15, fill='y')

        # --- 【新增 v2.7】地图编辑控制 ---
        self.map_edit_button = ttk.Button(toolbar, text="✍️ 编辑地图", command=self.toggle_map_editing)
        self.map_edit_button.pack(side=tk.LEFT)

        self.add_waypoint_button = ttk.Button(toolbar, text="+ 添加路径点", state=tk.DISABLED, command=self.add_waypoint_at_player)
        self.add_waypoint_button.pack(side=tk.LEFT, padx=5)

        self.director_status = ttk.Label(toolbar, text="导演:休息中", foreground="gray")
        self.director_status.pack(side=tk.RIGHT, padx=10)

        # 视觉显示
        self.vision_label = ttk.Label(panel, background="black")
        self.vision_label.grid(row=1, column=0, sticky="nsew")

    def create_script_panel(self):
        self.right_panel_notebook = ttk.Notebook(self)
        self.right_panel_notebook.grid(row=0, column=2, sticky="nsew", padx=(10, 0))

        self.actor_details_panel = ttk.Frame(self.right_panel_notebook, padding=10)
        script_editor_panel = ttk.Frame(self.right_panel_notebook, padding=10)

        self.right_panel_notebook.add(script_editor_panel, text="剧本编辑器")
        self.right_panel_notebook.add(self.actor_details_panel, text="演员/节点属性") # 修改标签页名称

        # 剧本编辑器的工具栏
        script_toolbar = ttk.Frame(script_editor_panel)
        script_toolbar.pack(fill='x', pady=(0, 5))
        ttk.Button(script_toolbar, text="保存剧本", command=self.save_script).pack(side=tk.LEFT)
        ttk.Button(script_toolbar, text="加载剧本", command=self.load_script).pack(side=tk.LEFT, padx=5)

        self.script_canvas = tk.Canvas(script_editor_panel, bg="#333333")
        self.script_canvas.pack(fill=tk.BOTH, expand=True)

        # --- 【升级 v2.5】绑定新的鼠标事件 ---
        # 左键拖拽节点和连线
        self.script_canvas.bind("<Button-1>", self.on_canvas_left_click)
        self.script_canvas.bind("<B1-Motion>", self.on_canvas_drag)
        self.script_canvas.bind("<ButtonRelease-1>", self.on_canvas_release)

        # 右键弹出菜单
        self.script_canvas.bind("<Button-3>", self.on_canvas_right_click)

        # 中键平移画布
        self.script_canvas.bind("<Button-2>", self.on_canvas_pan_start)
        self.script_canvas.bind("<B2-Motion>", self.on_canvas_drag)

        # 滚轮缩放画布 (区分 Windows/Linux 和 macOS)
        self.script_canvas.bind("<MouseWheel>", self.on_canvas_zoom) # Windows, Linux
        self.script_canvas.bind("<Button-4>", self.on_canvas_zoom) # Linux scroll up
        self.script_canvas.bind("<Button-5>", self.on_canvas_zoom) # Linux scroll down

        # 键盘快捷键
        self.script_canvas.bind("<Enter>", lambda e: self.script_canvas.focus_set())
        self.script_canvas.bind("<Key>", self.on_canvas_key_press)

        self.node_drag_data, self.line_drag_data = {}, {}
        self.show_actor_details(None) # 初始化右侧面板

    def draw_script(self):
        self.script_canvas.delete("all")
        # 绘制连接线
        for conn in self.director.script.connections:
            from_node, from_pin, to_node, to_pin = self.director.script.get_node(conn[0]), conn[1], self.director.script.get_node(conn[2]), conn[3]
            if from_node and to_node: self.draw_connection(from_node, from_pin, to_node, to_pin)
        # 绘制节点
        for node in self.director.script.nodes.values(): self.draw_node(node)

    def draw_node(self, node):
        # 使用世界坐标进行变换
        x1, y1 = self.world_to_screen(node.x, node.y)
        x2, y2 = self.world_to_screen(node.x + node.width, node.y + node.height)

        outline_color = "yellow" if node.id == self.selected_node_id else "cyan"
        outline_width = 3 if node.id == self.selected_node_id else 2

        self.script_canvas.create_rectangle(x1, y1, x2, y2, fill="#555555", outline=outline_color, width=outline_width, tags=(node.id, "node"))

        # 文本和引脚的位置也需要变换
        text_x, text_y = self.world_to_screen(node.x + node.width / 2, node.y + 15)
        font_size = int(10 * self.canvas_scale)
        if font_size < 1: font_size = 1 # 防止字体大小为0

        self.script_canvas.create_text(text_x, text_y, text=node.name, fill="white", tags=(node.id, "node_text"), font=("Segoe UI", font_size))

        pin_y_offset = 35
        for name, pin in node.inputs.items(): self.draw_pin(node, name, pin, True, pin_y_offset); pin_y_offset += 25
        pin_y_offset = 35
        for name, pin in node.outputs.items(): self.draw_pin(node, name, pin, False, pin_y_offset); pin_y_offset += 25

    def draw_pin(self, node, pin_name, pin_data, is_input, y_offset):
        world_x = node.x if is_input else node.x + node.width
        world_y = node.y + y_offset
        screen_x, screen_y = self.world_to_screen(world_x, world_y)

        radius = 4 * self.canvas_scale
        color = ScriptNode.node_type_colors.get(pin_data['type'], 'grey')
        # 确保半径不会太小以至于看不见
        if radius < 1: radius = 1
        self.script_canvas.create_oval(screen_x - radius, screen_y - radius, screen_x + radius, screen_y + radius, fill=color, tags=(node.id, f"pin_{pin_name}"))

        font_size = int(8 * self.canvas_scale)
        if font_size >= 1: # 字体太小时不显示
            text_world_x_offset = 8
            text_screen_x_offset, _ = self.world_to_screen(node.x + text_world_x_offset, node.y)
            base_screen_x, _ = self.world_to_screen(node.x, node.y)
            screen_offset = text_screen_x_offset - base_screen_x

            text_x = screen_x + screen_offset if is_input else screen_x - screen_offset
            anchor = "w" if is_input else "e"

            self.script_canvas.create_text(text_x, screen_y, text=pin_name, fill="white", anchor=anchor, tags=(node.id, f"pin_text_{pin_name}"), font=("Segoe UI", font_size))

    def draw_connection(self, from_node, from_pin, to_node, to_pin):
        from_world_y = from_node.y + 35 + list(from_node.outputs.keys()).index(from_pin) * 25
        to_world_y = to_node.y + 35 + list(to_node.inputs.keys()).index(to_pin) * 25

        from_sx, from_sy = self.world_to_screen(from_node.x + from_node.width, from_world_y)
        to_sx, to_sy = self.world_to_screen(to_node.x, to_world_y)

        color = ScriptNode.node_type_colors.get(from_node.outputs[from_pin]['type'], 'grey')
        width = max(1, 3 * self.canvas_scale)
        self.script_canvas.create_line(from_sx, from_sy, to_sx, to_sy, fill=color, width=width)



    def on_canvas_left_click(self, event):
        """【最终修正版】处理左键按下，采用更可靠的Alt键检测"""

        is_alt_pressed = False
        try:
            # Use the keyboard library if available, as it's more reliable
            is_alt_pressed = keyboard.is_pressed('alt')
        except Exception:
            # Fallback for environments where 'keyboard' might not work (e.g., no root on Linux)
            # This checks the state modifier from the event itself
            is_alt_pressed = (event.state & 0x8) or (event.state & 0x10000)

        if is_alt_pressed:
            items = self.script_canvas.find_overlapping(event.x-2, event.y-2, event.x+2, event.y+2)
            for item in reversed(items):
                tags = self.script_canvas.gettags(item)
                if tags and len(tags) > 1 and "pin_" in tags[1]:
                    node_id, pin_name = tags[0], tags[1].replace("pin_", "")
                    self.disconnect_pin(node_id, pin_name)
                    return

        # --- 后续的常规点击逻辑保持不变 ---
        self.interaction_state = 'IDLE'; self.drag_data = {}
        world_x, world_y = self.screen_to_world(event.x, event.y)
        items = self.script_canvas.find_overlapping(event.x - 2, event.y - 2, event.x + 2, event.y + 2)

        clicked_item = False
        if items:
            for item in reversed(items):
                tags = self.script_canvas.gettags(item)
                if tags:
                    node_id = tags[0]; pin_name = tags[1].replace("pin_","") if len(tags)>1 and "pin_" in tags[1] else None
                    if pin_name: # 优先判断是否点击了引脚
                        node = self.director.script.get_node(node_id)
                        if node and pin_name in node.outputs:
                            self.interaction_state = 'WIRING'
                            pin_world_y = node.y + 35 + list(node.outputs.keys()).index(pin_name) * 25
                            from_sx, from_sy = self.world_to_screen(node.x + node.width, pin_world_y)
                            self.drag_data = {"from_node": node, "from_pin": pin_name, "line": self.script_canvas.create_line(from_sx, from_sy, event.x, event.y, fill="yellow", width=3, dash=(4, 4))}
                            clicked_item = True; break
                    elif "node" in tags: # 如果不是引脚，再判断是否是节点主体
                        self.interaction_state = 'DRAGGING_NODE'
                        self.drag_data = {"id": tags[0], "start_screen_x": event.x, "start_screen_y": event.y, "last_world_x": world_x, "last_world_y": world_y}
                        clicked_item = True; break

        if not clicked_item:
            if self.selected_node_id:
                self.selected_node_id = None; self.clear_node_properties(); self.draw_script()

    def on_canvas_drag(self, event):
        """处理鼠标拖动"""
        if self.interaction_state == 'DRAGGING_NODE':
            world_x, world_y = self.screen_to_world(event.x, event.y)
            dx_world = world_x - self.drag_data['last_world_x']
            dy_world = world_y - self.drag_data['last_world_y']
            node = self.director.script.get_node(self.drag_data['id'])
            if node: node.x += dx_world; node.y += dy_world
            self.drag_data['last_world_x'] = world_x; self.drag_data['last_world_y'] = world_y
            self.draw_script()
        elif self.interaction_state == 'WIRING':
            line = self.drag_data.get("line")
            if line: self.script_canvas.coords(line, self.script_canvas.coords(line)[:2] + [event.x, event.y])
        elif self.interaction_state == 'PANNING':
             self.canvas_offset_x += (event.x - self.drag_data['last_x']) / self.canvas_scale
             self.canvas_offset_y += (event.y - self.drag_data['last_y']) / self.canvas_scale
             self.drag_data['last_x'], self.drag_data['last_y'] = event.x, event.y
             self.draw_script()


    def on_canvas_key_press(self, event):
        """【最终修正版】处理键盘快捷键，彻底移除了对所有废弃节点的引用"""
        # 获取当前鼠标在画布上的世界坐标
        canvas_x = self.script_canvas.canvasx(event.x)
        canvas_y = self.script_canvas.canvasy(event.y)

        # 删除选中的节点 (按 Delete 键)
        if event.keysym == 'Delete' and self.selected_node_id:
            self.delete_node_from_script(self.selected_node_id)
            self.show_node_properties(None) # 更新属性面板
            self.selected_node_id = None
            return # 处理完毕，不再执行后续

        # --- 【核心修正】彻底清理快捷键字典，只保留现有的原子节点 ---
        # 这个字典只在需要创建新节点时才会被评估
        if event.char and event.char.isalpha():
            key_to_node_map = {
                't': ("On Tick", OnTickNode),
                'q': ("Query Actors", QueryActorsNode),
                'p': ("Press Key", PressKeyNode),
                'h': ("Hold Key", HoldKeyNode),
                'r': ("Release Key", ReleaseKeyNode),
                'b': ("Branch (If)", BranchNode),
                's': ("Sequence", SequenceNode),
                'd': ("Distance Between", DistanceNode),
                'c': ("Compare >", CompareNode),
                'w': ("Wait", WaitNode),
                'm': ("Move Mouse", MoveMouseNode),
                'k': ("Mouse Click", MouseClickNode),
                'i': ("Type Text", TypeTextNode)
            }

            if event.char in key_to_node_map:
                name, node_class = key_to_node_map[event.char]
                # 模拟一个event对象，传递鼠标的世界坐标
                fake_event = type('FakeEvent', (object,), {'x': canvas_x, 'y': canvas_y})()
                self.add_node_to_script(node_class, name, fake_event)

# 在 MainApplication 类中

    def on_canvas_release(self, event):
        """【最终、最可靠的替换版本】处理鼠标松开，彻底修复连线逻辑"""
        if self.interaction_state == 'DRAGGING_NODE':
            # 判断是单击还是拖拽
            moved_dist_sq = (event.x - self.drag_data['start_screen_x'])**2 + (event.y - self.drag_data['start_screen_y'])**2
            if moved_dist_sq < self.DRAG_THRESHOLD_SQUARED:
                self.selected_node_id = self.drag_data['id']
                self.show_node_properties(self.director.script.get_node(self.selected_node_id))
                self.draw_script() # 重绘以高亮

        elif self.interaction_state == 'WIRING':
            # 无论如何，先删除临时的拖拽虚线
            self.script_canvas.delete(self.drag_data['line'])

            items = self.script_canvas.find_overlapping(event.x-2, event.y-2, event.x+2, event.y+2)

            connection_made = False
            for item in reversed(items):
                tags = self.script_canvas.gettags(item)
                if tags and len(tags) > 1 and "pin_" in tags[1]:
                    to_node_id, to_pin_name = tags[0], tags[1].replace("pin_", "")
                    from_node, from_pin_name = self.drag_data['from_node'], self.drag_data['from_pin']
                    to_node = self.director.script.get_node(to_node_id)

                    # --- 【核心逻辑修正】---
                    # 只有当这是一个合法的连接时，才执行后续操作
                    if to_node and to_pin_name in to_node.inputs and from_node.outputs[from_pin_name]['type'] == to_node.inputs[to_pin_name]['type']:

                        # 1. (仅对数据引脚) 移除任何已经连接到【目标输入引脚】的旧连接
                        if to_node.inputs[to_pin_name]['type'] != 'exec_flow':
                            self.director.script.connections = [
                                conn for conn in self.director.script.connections
                                if not (conn[2] == to_node_id and conn[3] == to_pin_name)
                            ]

                        # 2. 添加新连接
                        self.director.script.add_connection(from_node, from_pin_name, to_node, to_pin_name)
                        connection_made = True
                        break # 连接成功，停止遍历

            # 无论连接是否成功，都重绘画布
            self.draw_script()

        # 重置状态
        self.interaction_state = 'IDLE'
        self.drag_data = {}

    def on_canvas_right_click(self, event):
        items = self.script_canvas.find_withtag(tk.CURRENT)
        menu = tk.Menu(self.script_canvas, tearoff=0)

        # 如果右键点击在了已有的节点上，增加“删除”选项
        if items:
            tags = self.script_canvas.gettags(items[0])
            if "node" in tags:
                node_id_to_delete = tags[0]
                node_to_delete = self.director.script.get_node(node_id_to_delete)
                if node_to_delete:
                    menu.add_command(label=f"删除节点 '{node_to_delete.name}'",
                                    command=lambda: self.delete_node_from_script(node_id_to_delete))
                    menu.add_separator()

        # 添加所有可创建的节点类型到菜单中
        for name, node_class in NODE_TYPES.items():
            menu.add_command(label=f"添加: {name}",
                            command=lambda nc=node_class, n=name, ev=event: self.add_node_to_script(nc, n, ev))

        # 在鼠标位置弹出菜单
        menu.post(event.x_root, event.y_root)


    def add_node_to_script(self, node_class, name, event):
        # 将屏幕坐标转换为画布的世界坐标，确保缩放后位置正确
        world_x, world_y = self.screen_to_world(event.x, event.y)

        # 创建节点实例
        node = node_class(world_x, world_y)

        # 特殊处理需要额外输入的节点
        if isinstance(node, GetActorInfoNode):
            actors = self.repo.get_all_actors()
            if not actors:
                messagebox.showerror("错误", "演员库为空，请先在左侧创建演员。", parent=self)
                return

            actor_names = [a.name for a in actors]
            # 弹窗让用户选择一个演员
            actor_name = simpledialog.askstring("选择演员", f"请输入目标演员名称:\n(可选: {', '.join(actor_names)})", parent=self)

            actor_id = next((a.id for a in actors if a.name == actor_name), None)

            if actor_id:
                # 将用户选择的演员ID存入节点的输入引脚
                node.inputs['Actor']['value'] = actor_id
            else:
                if actor_name: # 如果用户输入了但没找到
                    messagebox.showerror("错误", f"未在演员库中找到名为 '{actor_name}' 的演员。", parent=self)
                return # 如果用户取消或输入无效，则不创建节点

        # 将新节点添加到剧本数据中
        self.director.script.add_node(node)

        # 重新绘制整个画布以显示新节点
        self.draw_script()


    # 在 MainApplication 类中
    def delete_node_from_script(self, node_id):
        """【修正版】从剧本中删除一个节点及其所有连接，并处理UI状态"""
        if not node_id: return

        # 1. 删除所有与该节点相关的连接
        self.director.script.connections = [
            conn for conn in self.director.script.connections
            if conn[0] != node_id and conn[2] != node_id
        ]

        # 2. 从节点字典中删除节点本身
        if node_id in self.director.script.nodes:
            del self.director.script.nodes[node_id]

        # 3. 【核心修正】如果被删除的节点是当前选中的，清空属性面板
        if node_id == self.selected_node_id:
            self.selected_node_id = None
            self.clear_node_properties()

        # 4. 重新绘制画布
        self.draw_script()

    def draw_text_with_chinese(self, frame, text, position, font_size=20, color=(255, 255, 255)):
        if not self.font_path:
            cv2.putText(frame, "Font file 'msyh.ttc' not found!", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
            return frame
        try:
            img_pil = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)); draw = ImageDraw.Draw(img_pil)
            font = ImageFont.truetype(self.font_path, font_size, encoding="utf-8"); draw.text(position, text, font=font, fill=color)
            return cv2.cvtColor(np.array(img_pil), cv2.COLOR_RGB2BGR)
        except Exception as e:
            # Fallback to putText if PIL fails for any reason
            print(f"Error drawing text with PIL: {e}")
            cv2.putText(frame, "Text-Draw Error", (position[0], position[1] + 20), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
            return frame

    def show_actor_context_menu(self, event):
        item_id = self.actor_tree.identify_row(event.y)
        if item_id: self.actor_tree.selection_set(item_id); self.actor_context_menu.post(event.x_root, event.y_root)

    def rename_selected_actor(self):
        if not self.selected_actor_id: return
        actor = self.repo.get_actor(self.selected_actor_id)
        new_name = simpledialog.askstring("重命名", f"为 '{actor.name}' 输入新名称:", initialvalue=actor.name, parent=self)
        if new_name and new_name != actor.name: actor.name = new_name; self.repo.save(); self.refresh_actor_tree(); self.actor_tree.selection_set(self.selected_actor_id)

    def set_as_player(self):
        if not self.selected_actor_id: return
        self.player_actor_id = self.selected_actor_id
        actor = self.repo.get_actor(self.player_actor_id)
        messagebox.showinfo("设置成功", f"演员 '{actor.name}' 已被设为当前主角。", parent=self)
        self.refresh_actor_tree()

    def add_new_actor(self):
        name = simpledialog.askstring("新建演员", "请输入演员名称:", parent=self)
        if name:
            actor = self.repo.add_actor(name); self.repo.save(); self.refresh_actor_tree()
            self.actor_tree.selection_set(actor.id)

    def delete_selected_actor(self):
        if not self.selected_actor_id: return
        actor = self.repo.get_actor(self.selected_actor_id)
        if messagebox.askyesno("确认删除", f"确定要删除演员 '{actor.name}' 及其所有图片吗?", parent=self):
            # Correctly iterate over a copy of the list when removing items
            for img_data in list(actor.images):
                img_path = img_data.get('path')
                if img_path and os.path.exists(img_path):
                    try:
                        os.remove(img_path)
                    except OSError as e:
                        print(f"Error deleting file {img_path}: {e}")
            del self.repo.actors[self.selected_actor_id]
            self.repo.save()
            self.refresh_actor_tree(); self.show_actor_details(None)


    def on_actor_select(self, event):
        """【修正】当在左侧演员列表中选中一个项目时被调用。"""
        selected_items = self.actor_tree.selection()
        if selected_items:
            self.selected_actor_id = selected_items[0]
            actor = self.repo.get_actor(self.selected_actor_id)
            self.show_actor_details(actor)


    def refresh_actor_tree(self):
        for i in self.actor_tree.get_children(): self.actor_tree.delete(i)
        for actor_id, actor in self.repo.actors.items():
            text = actor.name
            if actor_id == self.player_actor_id: text = f"▶ {actor.name} (主角)"
            self.actor_tree.insert("", "end", iid=actor_id, text=text)

    def show_actor_details(self, actor):
        """【修正】显示演员详情，负责调度UI构建并切换面板"""
        self._build_actor_details_ui(actor)
        self.right_panel_notebook.select(self.actor_details_panel)



    def delete_actor_image(self, image_data_to_delete):
        """【修正版】删除指定的一张模板图片，接收的是一个字典"""
        if not self.selected_actor_id: return
        actor = self.repo.get_actor(self.selected_actor_id)

        path_str = image_data_to_delete.get('path')
        if not path_str:
            messagebox.showerror("错误", "无法删除，图片数据损坏。", parent=self)
            return

        if messagebox.askyesno("确认", f"确定要删除这张图片吗?\n{os.path.basename(path_str)}", parent=self):
            if image_data_to_delete in actor.images:
                actor.images.remove(image_data_to_delete)

            if os.path.exists(path_str):
                try:
                    os.remove(path_str)
                except Exception as e:
                    print(f"删除文件失败: {e}")

            actor.load_cv_images()
            self.repo.save()
            self.show_actor_details(actor)


    def capture_new_template(self):
        """【全新修正】的智能截图函数，修复了文件处理逻辑"""
        if not self.selected_actor_id: return
        actor = self.repo.get_actor(self.selected_actor_id)

        self.master.withdraw()
        time.sleep(0.3)

        capture_data = {'anchor': None, 'roi': None}
        img_fullscreen = None

        try:
            with mss.mss() as sct:
                sct_img = sct.shot(mon=-1, output='_capture.png')
            img_fullscreen = cv2.imread('_capture.png')
            if img_fullscreen is None: raise Exception("无法读取截图文件")

            def select_anchor_callback(event, x, y, flags, param):
                if event == cv2.EVENT_LBUTTONDOWN:
                    capture_data['anchor'] = (x, y)
                    img_with_marker = img_fullscreen.copy()
                    cv2.drawMarker(img_with_marker, (x,y), (0,0,255), cv2.MARKER_CROSS, 20, 2)
                    cv2.putText(img_with_marker, "Anchor Set! Now select a feature ROI.", (x+15, y-15), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0,0,255), 2)
                    cv2.imshow("截图工具", img_with_marker)

            cv2.namedWindow("截图工具", cv2.WND_PROP_FULLSCREEN)
            cv2.setWindowProperty("截图工具", cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)
            cv2.imshow("截图工具", img_fullscreen)
            cv2.setMouseCallback("截图工具", select_anchor_callback)

            print("请在截图上【单击】以设定'全局锚点'的精确位置... (按 ESC 键取消)")
            while capture_data['anchor'] is None:
                # The waitKey checks for a key press for 50ms.
                # If ESC (ASCII 27) is pressed, it raises an exception to cancel the operation.
                if cv2.waitKey(50) & 0xFF == 27:
                    raise Exception("操作被用户取消。")

            print("锚点已设定！现在请【框选】一个特征区域，然后按 Enter 或 Space... (按 ESC 键取消)")
            rect = cv2.selectROI("截图工具", img_fullscreen, False, False)

            if rect[2] > 0 and rect[3] > 0:
                capture_data['roi'] = rect
            else:
                raise Exception("操作取消：未选择有效的特征区域。")

        except Exception as e:
            messagebox.showerror("截图失败", f"操作失败: {e}", parent=self)
        finally:
            cv2.destroyAllWindows()
            if os.path.exists('_capture.png'): os.remove('_capture.png')
            self.master.deiconify()

        if capture_data['anchor'] and capture_data['roi']:
            anchor_pos_screen = capture_data['anchor']
            rect = capture_data['roi']

            template_img = img_fullscreen[rect[1]:rect[1]+rect[3], rect[0]:rect[0]+rect[2]]
            feature_center_screen = (rect[0] + rect[2] // 2, rect[1] + rect[3] // 2)

            relative_pos = (
                feature_center_screen[0] - anchor_pos_screen[0],
                feature_center_screen[1] - anchor_pos_screen[1]
            )

            img_filename = f"{actor.id}_{int(time.time())}.png"
            img_path = os.path.join(self.repo.base_path, img_filename)
            cv2.imwrite(img_path, template_img)

            actor.add_image(img_path, relative_pos)
            self.repo.save()
            self.show_actor_details(actor)
            self.log('INFO', f"为'{actor.name}'添加了新模板，相对偏移: {relative_pos}")

    def on_closing(self):
        if messagebox.askokcancel("退出", "你确定要退出引擎吗?", parent=self): self.director.stop(); self.master.destroy()

    def update_gui_display(self):
        if not self.director.is_running:
            container_w, container_h = self.vision_label.winfo_width(), self.vision_label.winfo_height()
            if container_w > 1 and container_h > 1:
                frame = np.zeros((container_h, container_w, 3), dtype=np.uint8); text = "导演休息中 (请选择窗口并开拍)"
                frame = self.draw_text_with_chinese(frame, text, (50, container_h // 2 - 20), font_size=30, color=(200, 200, 200))
                self.update_image_widget(self.vision_label, frame)
        self.master.after(100, self.update_gui_display)

    def queue_gui_update(self, frame, results): self.master.after(0, self.process_gui_update, frame, results)
    def process_gui_update(self, frame, results):
        for actor_id, result_list in results.items():
            actor = self.repo.get_actor(actor_id)
            if actor:
                for result in result_list:
                    anchor_pos = result['pos']
                    conf = result['confidence']

                    cv2.drawMarker(frame, anchor_pos, (0, 255, 0), cv2.MARKER_CROSS, 20, 2)

                    text = f"{actor.name} ({conf:.2f})"
                    frame = self.draw_text_with_chinese(frame, text, (anchor_pos[0] + 15, anchor_pos[1] - 25), font_size=16, color=(0, 255, 255))

        self.update_image_widget(self.vision_label, frame)

    def update_image_widget(self, label, cv2_image):
        try:
            container_w, container_h = label.winfo_width(), label.winfo_height()
            if container_w <= 1 or container_h <= 1: return
            img_h, img_w, _ = cv2_image.shape; scale = min(container_w / img_w, container_h / img_h)
            new_w, new_h = int(img_w * scale), int(img_h * scale)
            if new_w <= 0 or new_h <= 0: return
            resized_img = cv2.resize(cv2_image, (new_w, new_h), interpolation=cv2.INTER_AREA)
            img_rgb = cv2.cvtColor(resized_img, cv2.COLOR_BGR2RGB); pil_img = Image.fromarray(img_rgb)
            self.photo_image = ImageTk.PhotoImage(image=pil_img); label.config(image=self.photo_image)
        except Exception: pass

    def select_game_window(self):
        if not IS_WINDOWS or not win32gui:
            messagebox.showerror("Unsupported Operation", "Window selection is only available on Windows with pywin32 installed.")
            return
        threading.Thread(target=self._wait_for_window_selection, daemon=True).start()

    def _wait_for_window_selection(self):
        self.master.after(0, self.director_status.config, {"text": "请按F12选择窗口...", "foreground": "blue"})
        try:
            keyboard.wait('f12')
            pos = win32gui.GetCursorPos()
            hwnd = win32gui.WindowFromPoint(pos)
            rect = win32gui.GetWindowRect(hwnd)
            self.director.game_window_rect = {'top': rect[1], 'left': rect[0], 'width': rect[2] - rect[0], 'height': rect[3] - rect[1]}
            self.master.after(0, self.on_window_selected)
        except Exception as e:
            self.master.after(0, self.director_status.config, {"text": f"选择失败: {e}", "foreground": "red"})

    def on_window_selected(self): self.director_status.config(text="窗口已锁定", foreground="green"); self.btn_director_start.config(state=tk.NORMAL)
    def on_director_start(self): self.director_status.config(text="导演:开拍!", foreground="green"); self.btn_director_start.config(state=tk.DISABLED); self.btn_director_stop.config(state=tk.NORMAL)
    def on_director_stop(self):
        self.director_status.config(text="导演:休息中", foreground="gray")
        if self.director.game_window_rect: self.btn_director_start.config(state=tk.NORMAL)
        self.btn_director_stop.config(state=tk.DISABLED)

    def save_script(self):
        filepath = filedialog.asksaveasfilename(
            defaultextension=".json",
            filetypes=[("JSON Script Files", "*.json"), ("All Files", "*.*")],
            title="保存剧本"
        )
        if not filepath: return

        script_data = {
            "nodes": [],
            "connections": self.director.script.connections
        }
        for node_id, node in self.director.script.nodes.items():
            node_data = {
                "id": node.id,
                "name": node.name,
                "class": node.__class__.__name__,
                "x": node.x,
                "y": node.y,
                "inputs": node.inputs
            }
            script_data["nodes"].append(node_data)

        try:
            with open(filepath, 'w', encoding='utf-8') as f:
                json.dump(script_data, f, indent=4)
            messagebox.showinfo("成功", "剧本已成功保存！", parent=self)
        except Exception as e:
            messagebox.showerror("错误", f"保存剧本失败: {e}", parent=self)

    def load_script(self):
        filepath = filedialog.askopenfilename(
            filetypes=[("JSON Script Files", "*.json"), ("All Files", "*.*")],
            title="加载剧本"
        )
        if not filepath: return

        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                script_data = json.load(f)

            new_script = Script()
            for node_data in script_data.get("nodes", []):
                class_name = node_data.get("class")
                if not class_name:
                    print(f"警告: 节点数据缺少 'class' 键, 跳过。 ID: {node_data.get('id')}")
                    continue

                # Use globals() to find the class by its name string
                node_class = globals().get(class_name)
                if not node_class or not issubclass(node_class, ScriptNode):
                    print(f"警告: 找不到或无效的节点类 '{class_name}', 跳过。")
                    continue

                node = node_class(node_data["x"], node_data["y"])
                node.id = node_data["id"]

                saved_inputs = node_data.get("inputs", {})
                for pin_name, pin_data in node.inputs.items():
                    if pin_name in saved_inputs and 'value' in saved_inputs[pin_name]:
                        pin_data['value'] = saved_inputs[pin_name]['value']

                new_script.add_node(node)

            new_script.connections = script_data.get("connections", [])
            self.director.script = new_script
            self.draw_script()
            messagebox.showinfo("成功", "剧本已成功加载！", parent=self)
        except Exception as e:
            messagebox.showerror("错误", f"加载剧本失败: {e}", parent=self)
            print(f"加载剧本时发生详细错误:\n{traceback.format_exc()}")

    def create_log_panel(self, parent_frame):
        panel = ttk.Labelframe(parent_frame, text="实时日志", padding=10)
        panel.grid(row=1, column=0, sticky="nsew", pady=(10, 0))
        panel.grid_rowconfigure(0, weight=1); panel.grid_columnconfigure(0, weight=1)

        self.log_text = tk.Text(panel, state='disabled', wrap=tk.WORD, font=("Consolas", 9), height=10, background="#2b2b2b", foreground="#a9b7c6")
        self.log_text.grid(row=0, column=0, sticky="nsew")

        scrollbar = ttk.Scrollbar(panel, command=self.log_text.yview)
        scrollbar.grid(row=0, column=1, sticky='ns')
        self.log_text['yscrollcommand'] = scrollbar.set

        self.log_text.tag_config('INFO', foreground='#6a8759')
        self.log_text.tag_config('DEBUG', foreground='gray')
        self.log_text.tag_config('ACTION', foreground='#cc7832')
        self.log_text.tag_config('WARN', foreground='#ffc66d')
        self.log_text.tag_config('ERROR', foreground='#ff6b68')

    def log(self, level, message):
        self.master.after(0, self._add_log_message, level, message)

    def _add_log_message(self, level, message):
        try:
            log_time = time.strftime("%H:%M:%S")
            full_message = f"[{log_time}] [{level.upper()}] {message}\n"

            self.log_text.config(state='normal')
            self.log_text.insert(tk.END, full_message, level.upper())
            self.log_text.config(state='disabled')

            self.log_text.see(tk.END)
        except Exception as e:
            print(f"写入日志时发生错误: {e}")

    def on_canvas_pan_start(self, event):
        self.interaction_state = 'PANNING'
        self.drag_data = {'last_x': event.x, 'last_y': event.y}

    def on_canvas_zoom(self, event):
        scale_factor = 1.0
        if hasattr(event, 'delta') and event.delta: scale_factor = 1.1 if event.delta > 0 else 0.9
        elif event.num == 4: scale_factor = 1.1
        elif event.num == 5: scale_factor = 0.9
        else: return

        world_x_before, world_y_before = self.screen_to_world(event.x, event.y)
        self.canvas_scale *= scale_factor
        world_x_after, world_y_after = self.screen_to_world(event.x, event.y)

        self.canvas_offset_x += world_x_before - world_x_after
        self.canvas_offset_y += world_y_before - world_y_after

        self.draw_script()

    def show_node_properties(self, node):
        self._build_node_properties_ui(node)
        self.right_panel_notebook.select(self.actor_details_panel)

    def clear_node_properties(self):
        self._build_node_properties_ui(None)

    def world_to_screen(self, world_x, world_y):
        screen_x = (world_x + self.canvas_offset_x) * self.canvas_scale
        screen_y = (world_y + self.canvas_offset_y) * self.canvas_scale
        return screen_x, screen_y

    def screen_to_world(self, screen_x, screen_y):
        world_x = (screen_x / self.canvas_scale) - self.canvas_offset_x
        world_y = (screen_y / self.canvas_scale) - self.canvas_offset_y
        return world_x, world_y

    def toggle_map_editing(self):
        self.is_map_editing = not self.is_map_editing
        state = tk.NORMAL if self.is_map_editing else tk.DISABLED
        self.add_waypoint_button.config(state=state)
        if self.is_map_editing:
            self.map_edit_button.config(text="✅ 完成编辑")
            self.director.stop()
            self.btn_director_start.config(state=tk.DISABLED)
            self.log('INFO', "已进入地图编辑模式。")
        else:
            self.map_edit_button.config(text="✍️ 编辑地图")
            if self.director.game_window_rect:
                self.btn_director_start.config(state=tk.NORMAL)
            self.log('INFO', "已退出地图编辑模式。")

    def add_waypoint_at_player(self):
        if not self.player_actor_id:
            messagebox.showwarning("操作失败", "请先在演员库中右键指定一个'主角'。", parent=self)
            return

        player_result = self.director.recognition_results.get(self.player_actor_id)
        if not player_result:
            messagebox.showwarning("操作失败", "在当前画面中找不到'主角'，无法确定位置。", parent=self)
            return

        player_pos = player_result[0]['pos']

        waypoint_name = simpledialog.askstring("新建路径点", "请输入路径点名称:", initialvalue=f"Waypoint_{len(self.repo.actors)}", parent=self)
        if not waypoint_name: return

        actor = Actor(waypoint_name, actor_type="waypoint")
        actor.pos = player_pos

        self.repo.actors[actor.id] = actor
        self.repo.save()
        self.refresh_actor_tree()
        self.log('INFO', f"已在坐标 {player_pos} 创建路径点 '{waypoint_name}'。")

    def open_actor_editor(self, event=None):
        if not self.selected_actor_id: return
        actor = self.repo.get_actor(self.selected_actor_id)
        if actor.actor_type != 'template':
            messagebox.showinfo("提示", "只有'模板(template)'类型的演员可以被编辑。", parent=self)
            return

        messagebox.showinfo("待开发", "演员编辑器窗口功能正在开发中！", parent=self)

    def _build_actor_details_ui(self, actor):
        panel = self.actor_details_panel
        for widget in panel.winfo_children():
            widget.destroy()

        if not actor:
            ttk.Label(panel, text="未选中任何演员。\n\n在左侧列表选择一个演员以查看其详情。", justify=tk.LEFT).pack(padx=10, pady=10, anchor='nw')
            return

        info_frame = ttk.Frame(panel); info_frame.pack(fill='x', pady=5, padx=5)
        ttk.Label(info_frame, text=f"名称: {actor.name}").pack(anchor='w')
        ttk.Label(info_frame, text=f"ID: {actor.id}").pack(anchor='w')
        ttk.Button(info_frame, text="从屏幕截取新图", command=self.capture_new_template).pack(fill='x', pady=5)

        settings_frame = ttk.Frame(info_frame); settings_frame.pack(fill='x', pady=5)
        ttk.Label(settings_frame, text="识别阈值:").grid(row=0, column=0, sticky='w', pady=2)
        self.threshold_var = tk.DoubleVar(value=actor.threshold)
        threshold_scale = ttk.Scale(settings_frame, from_=0.1, to=1.0, orient='horizontal', variable=self.threshold_var, command=self.update_actor_threshold)
        threshold_scale.grid(row=0, column=1, sticky='ew');
        self.threshold_label = ttk.Label(settings_frame, text=f"{actor.threshold:.2f}", width=5)
        self.threshold_label.grid(row=0, column=2, padx=5)
        settings_frame.grid_columnconfigure(1, weight=1)

        ttk.Separator(panel).pack(fill='x', pady=10)

        ttk.Label(panel, text="模板图片 (可独立编辑偏移):").pack(anchor='w', padx=5)

        canvas_frame = ttk.Frame(panel); canvas_frame.pack(fill='both', expand=True, padx=5, pady=5)
        canvas = tk.Canvas(canvas_frame, background="#f0f0f0"); scrollbar = ttk.Scrollbar(canvas_frame, orient="vertical", command=canvas.yview)
        scrollable_frame = ttk.Frame(canvas); scrollable_frame.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all"))); canvas.create_window((0, 0), window=scrollable_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set); canvas.pack(side="left", fill="both", expand=True); scrollbar.pack(side="right", fill="y")

        for img_data in actor.images:
            item_frame = ttk.Labelframe(scrollable_frame, text=os.path.basename(img_data['path']), padding=5)
            item_frame.pack(fill='x', pady=3)

            preview_container = ttk.Frame(item_frame)
            preview_container.pack(side="left", padx=(0, 10))
            try:
                pil_img = Image.open(img_data['path']); pil_img.thumbnail((80, 80)); tk_photo = ImageTk.PhotoImage(pil_img)
                img_label = ttk.Label(preview_container, image=tk_photo); img_label.image = tk_photo; img_label.pack()
            except:
                ttk.Label(preview_container, text="图片\n丢失", foreground="red").pack()

            editor_container = ttk.Frame(item_frame)
            editor_container.pack(side="left", expand=True, fill="x")

            ttk.Label(editor_container, text="相对偏移 X:").grid(row=0, column=0, sticky='w')
            rel_x_var = tk.IntVar(value=img_data['relative_pos'][0])
            ttk.Entry(editor_container, textvariable=rel_x_var, width=6).grid(row=0, column=1, sticky='w', padx=5)

            ttk.Label(editor_container, text="相对偏移 Y:").grid(row=1, column=0, sticky='w')
            rel_y_var = tk.IntVar(value=img_data['relative_pos'][1])
            ttk.Entry(editor_container, textvariable=rel_y_var, width=6).grid(row=1, column=1, sticky='w', padx=5)

            btn_container = ttk.Frame(editor_container)
            btn_container.grid(row=0, column=2, rowspan=2, sticky='e', padx=10)

            update_btn = ttk.Button(btn_container, text="应用", width=6,
                                    command=lambda data=img_data, x=rel_x_var, y=rel_y_var: self.update_template_offset(data, x, y))
            update_btn.pack(pady=2)

            delete_btn = ttk.Button(btn_container, text="删除", width=6,
                                    command=lambda data=img_data: self.delete_actor_image(data))
            delete_btn.pack()

            editor_container.grid_columnconfigure(2, weight=1)

    def _build_node_properties_ui(self, node):
        panel = self.actor_details_panel
        for widget in panel.winfo_children():
            widget.destroy()

        if not node:
            ttk.Label(panel, text="未选中任何节点。\n\n在画布上单击一个节点以编辑其属性。", justify=tk.LEFT).pack(padx=10, pady=10, anchor='nw')
            return

        ttk.Label(panel, text=f"属性: {node.name}", font=("Segoe UI", 12, "bold")).pack(anchor='w', pady=(0,10), padx=5)
        info_frame = ttk.Labelframe(panel, text="节点信息", padding=10); info_frame.pack(fill='x', padx=5, pady=5)
        genealogy = getattr(node, 'node_genealogy', '未知'); ttk.Label(info_frame, text=f"谱系: {genealogy}", foreground="gray").pack(anchor='w')
        description = getattr(node, 'node_description', '暂无描述。'); desc_label = ttk.Label(info_frame, text=description, wraplength=320, justify=tk.LEFT); desc_label.pack(anchor='w', pady=(5,0))

        params_frame = ttk.Labelframe(panel, text="参数编辑", padding=10); params_frame.pack(fill='x', padx=5, pady=5)
        has_params = False

        if isinstance(node, (QueryActorsNode, GetActorInfoNode)):
            has_params = True
            pin_name = 'Actor Type' if isinstance(node, QueryActorsNode) else 'Actor'
            ttk.Label(params_frame, text="目标演员:").pack(anchor='w')
            actor_names = [a.name for a in self.repo.get_all_actors()]

            actor_name_var = tk.StringVar()
            current_actor_id = node.inputs[pin_name].get('value')
            if current_actor_id:
                selected_actor = self.repo.get_actor(current_actor_id)
                if selected_actor:
                    actor_name_var.set(selected_actor.name)

            combo = ttk.Combobox(params_frame, values=actor_names, textvariable=actor_name_var, state="readonly")
            combo.pack(fill='x', pady=2)

            def on_actor_changed(event):
                selected_name = actor_name_var.get()
                actor_id = next((a.id for a in self.repo.get_all_actors() if a.name == selected_name), None)
                if actor_id:
                    node.inputs[pin_name]['value'] = actor_id
                    self.log('INFO', f"节点 '{node.name}' 的目标已更改为 '{selected_name}'")

            combo.bind("<<ComboboxSelected>>", on_actor_changed)

        if isinstance(node, CompareNode):
            has_params = True; ttk.Label(params_frame, text="比较值 B:").pack(anchor='w')
            var = tk.DoubleVar(value=node.inputs['B'].get('value')); entry = ttk.Entry(params_frame, textvariable=var); entry.pack(fill='x', pady=2)
            def on_value_changed(*args):
                try: node.inputs['B']['value'] = var.get()
                except: pass
            var.trace_add("write", on_value_changed)

        if isinstance(node, (PressKeyNode, HoldKeyNode, ReleaseKeyNode)):
            has_params = True; ttk.Label(params_frame, text="按键 (Key):").pack(anchor='w')
            var = tk.StringVar(value=node.inputs['Key'].get('value')); entry = ttk.Entry(params_frame, textvariable=var); entry.pack(fill='x', pady=2)
            var.trace_add("write", lambda *_: setattr(node.inputs['Key'], 'value', var.get()))

        if isinstance(node, WaitNode):
            has_params = True; ttk.Label(params_frame, text="等待秒数 (Seconds):").pack(anchor='w')
            var = tk.DoubleVar(value=node.inputs['Seconds'].get('value')); entry = ttk.Entry(params_frame, textvariable=var); entry.pack(fill='x', pady=2)
            def on_value_changed(*args):
                try: node.inputs['Seconds']['value'] = var.get()
                except: pass
            var.trace_add("write", on_value_changed)

        if isinstance(node, MouseClickNode):
            has_params = True; ttk.Label(params_frame, text="按钮 (Button):").pack(anchor='w')
            var = tk.StringVar(value=node.inputs['Button'].get('value'))
            combo = ttk.Combobox(params_frame, values=['left', 'right', 'middle'], textvariable=var, state="readonly")
            combo.pack(fill='x', pady=2)
            def on_value_changed(event):
                node.inputs['Button']['value'] = var.get()
            combo.bind("<<ComboboxSelected>>", on_value_changed)

        if isinstance(node, TypeTextNode):
            has_params = True; ttk.Label(params_frame, text="输入文本 (Text):").pack(anchor='w')
            var = tk.StringVar(value=node.inputs['Text'].get('value')); entry = ttk.Entry(params_frame, textvariable=var); entry.pack(fill='x', pady=2)
            var.trace_add("write", lambda *_: setattr(node.inputs['Text'], 'value', var.get()))

        if isinstance(node, GetCoordinateValueNode):
            has_params = True; ttk.Label(params_frame, text="提取轴 (Axis):").pack(anchor='w')
            var = tk.StringVar(value=node.inputs['Axis'].get('value'))
            combo = ttk.Combobox(params_frame, values=['x', 'y'], textvariable=var, state="readonly")
            combo.pack(fill='x', pady=2)
            def on_value_changed(event):
                node.inputs['Axis']['value'] = var.get()
            combo.bind("<<ComboboxSelected>>", on_value_changed)

        if not has_params:
            ttk.Label(params_frame, text="此节点没有可编辑的参数。", foreground="gray").pack()

        debug_frame = ttk.Labelframe(panel, text="调试信息", padding=10); debug_frame.pack(fill='x', padx=5, pady=5)
        ttk.Label(debug_frame, text=f"Node ID: {node.id}", foreground="gray", wraplength=320).pack(anchor='w')

    def update_actor_threshold(self, value):
        if not self.selected_actor_id: return
        actor = self.repo.get_actor(self.selected_actor_id)

        try:
            new_threshold = round(float(value), 2)
            actor.threshold = new_threshold
            self.threshold_label.config(text=f"{new_threshold:.2f}")
            if hasattr(self, '_save_debounce_timer') and self._save_debounce_timer:
                self.master.after_cancel(self._save_debounce_timer)
            self._save_debounce_timer = self.master.after(500, self.repo.save)
        except: pass

    def update_template_offset(self, image_data, x_var, y_var):
        try:
            new_x = x_var.get()
            new_y = y_var.get()
            image_data['relative_pos'] = (new_x, new_y)
            self.repo.save()
            self.log('INFO', f"已更新模板 {os.path.basename(image_data['path'])} 的偏移为 ({new_x}, {new_y})")
        except Exception as e:
            messagebox.showerror("更新失败", f"无法更新偏移量: {e}", parent=self)

    def disconnect_pin(self, node_id, pin_name, redraw=True):
        node = self.director.script.get_node(node_id)
        if not node: return

        connections_to_remove = []
        if pin_name in node.outputs:
            connections_to_remove.extend([conn for conn in self.director.script.connections if conn[0] == node_id and conn[1] == pin_name])
        if pin_name in node.inputs:
            connections_to_remove.extend([conn for conn in self.director.script.connections if conn[2] == node_id and conn[3] == pin_name])

        if connections_to_remove:
            self.log('INFO', f"断开引脚 '{pin_name}' 的 {len(connections_to_remove)} 条连接。")
            for conn in connections_to_remove:
                if conn in self.director.script.connections:
                    self.director.script.connections.remove(conn)
            if redraw:
                self.draw_script()
