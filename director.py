import threading
import queue
import time
import cv2
import numpy as np
import mss

try:
    import pydirectinput
except (ImportError, OSError):
    pydirectinput = None

from models import Script
from nodes import OnTickNode, BranchNode, SequenceNode

# ==============================================================================
# 控制器层 (Controller)
# ==============================================================================
class StageDirector:
    def __init__(self, app_instance):
        self.app = app_instance
        self.logger = self.app.log # 【新增】获取日志记录器的引用
        self.is_running = False
        self.game_window_rect = None
        self.recognition_results = {}
        self.script = Script()
        self.frame_queue = queue.Queue(maxsize=2)
        self.capture_thread, self.director_thread = None, None

    def start(self):
        if self.game_window_rect and not self.is_running:
            self.logger('INFO', "导演启动，开始拍摄...")
            self.is_running = True
            self.capture_thread = threading.Thread(target=self._capture_loop, daemon=True); self.capture_thread.start()
            self.director_thread = threading.Thread(target=self._director_loop, daemon=True); self.director_thread.start()
            self.app.on_director_start()

    def stop(self):
        if self.is_running: # 避免重复打印
            self.is_running = False
            self.logger('INFO', "导演停机。")
            if pydirectinput:
                try:
                    self.logger('DEBUG', "正在停止所有移动...")
                    pydirectinput.keyUp('left'); pydirectinput.keyUp('right')
                    pydirectinput.keyUp('up'); pydirectinput.keyUp('down')
                except Exception as e:
                    self.logger('ERROR', f"尝试松开按键时出错: {e}")
            else:
                self.logger('WARN', "PyDirectInput不可用，跳过松开按键。")
            self.app.on_director_stop()

    def _capture_loop(self):
        with mss.mss() as sct:
            while self.is_running:
                try:
                    img_raw = sct.grab(self.game_window_rect)
                    frame = cv2.cvtColor(np.array(img_raw), cv2.COLOR_BGRA2BGR)
                    if not self.frame_queue.full(): self.frame_queue.put_nowait(frame)
                except Exception as e:
                    if "pywintypes.error" in str(e): print("游戏窗口关闭，停止截图。"); self.stop()
                    else: print(f"截图线程错误: {e}"); time.sleep(1)

    def _director_loop(self):
        while self.is_running:
            try:
                frame = self.frame_queue.get(timeout=1)
                self.recognize_actors(frame); self.execute_script(); self.app.queue_gui_update(frame, self.recognition_results)
            except queue.Empty: continue
            except Exception as e: print(f"导演线程错误: {e}")

    def execute_script(self):
        """【升级版】执行剧本，支持Sequence节点"""

        def get_pin_value(node, pin_name):
            if hasattr(node, f"_output_cache_{pin_name}"): return node.outputs[pin_name]['value']
            for in_pin_name, in_pin_data in node.inputs.items():
                for conn in self.script.connections:
                    if conn[2] == node.id and conn[3] == in_pin_name:
                        from_node = self.script.get_node(conn[0]); from_pin_name = conn[1]
                        if from_node and from_pin_name in from_node.outputs:
                            in_pin_data['value'] = get_pin_value(from_node, from_pin_name)
            node.execute(self)
            calculated_value = node.outputs[pin_name]['value']; setattr(node, f"_output_cache_{pin_name}", True)
            return calculated_value

        tick_nodes = [node for node in self.script.nodes.values() if isinstance(node, OnTickNode)]

        for start_node in tick_nodes:
            for node in self.script.nodes.values():
                for pin_name in node.outputs:
                    if hasattr(node, f"_output_cache_{pin_name}"): delattr(node, f"_output_cache_{pin_name}")

            exec_stack = [self.script.get_next_exec_node_id(start_node.id)]
            visited_in_tick = {start_node.id}

            while exec_stack:
                current_node_id = exec_stack.pop(0)
                if not current_node_id or current_node_id in visited_in_tick: continue

                visited_in_tick.add(current_node_id)
                node = self.script.get_node(current_node_id)
                if not node: continue

                for in_pin_name, in_pin_data in node.inputs.items():
                    if in_pin_data['type'] != 'exec_flow':
                        for conn in self.script.connections:
                            if conn[2] == node.id and conn[3] == in_pin_name:
                                from_node = self.script.get_node(conn[0]); from_pin_name = conn[1]
                                if from_node and from_pin_name in from_node.outputs:
                                    in_pin_data['value'] = get_pin_value(from_node, from_pin_name)

                self.logger('DEBUG', f"Executing Node: [{node.name}]")
                node.execute(self)

                if isinstance(node, BranchNode):
                    condition_value = node.inputs['Condition'].get('value')
                    self.logger('DEBUG', f"Branch Condition is: {condition_value}")
                    next_node_id = self.script.get_next_exec_node_id(node.id, "▶ True") if condition_value else self.script.get_next_exec_node_id(node.id, "▶ False")
                    if next_node_id: exec_stack.insert(0, next_node_id) # 插入到队列头，优先执行
                elif isinstance(node, SequenceNode):
                    next_nodes = []
                    for i in range(1, 10):
                        pin_name = f"▶ Then {i}"
                        if pin_name in node.outputs:
                            next_node_id = self.script.get_next_exec_node_id(node.id, pin_name)
                            if next_node_id: next_nodes.append(next_node_id)
                        else: break
                    # 按顺序插入到执行栈的头部
                    exec_stack[:0] = next_nodes
                else:
                    next_node_id = self.script.get_next_exec_node_id(node.id)
                    if next_node_id: exec_stack.insert(0, next_node_id)

    def recognize_actors(self, frame):
        """【修正版】使用新的数据模型进行识别"""
        self.recognition_results = {}
        frame_gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

        for actor_id, actor in self.app.repo.actors.items():
            if actor.actor_type != "template" or not actor.images: continue

            all_matches = []

            # 遍历演员的每一张模板图数据
            for img_data in actor.images:
                template_path = img_data['path']
                relative_pos = img_data['relative_pos']

                # 【核心修正】从 cv_images 字典中按路径获取图像
                template = actor.cv_images.get(template_path)

                if template is None or template.shape[0] > frame_gray.shape[0] or template.shape[1] > frame_gray.shape[1]:
                    continue

                res = cv2.matchTemplate(frame_gray, template, cv2.TM_CCOEFF_NORMED)
                loc = np.where(res >= actor.threshold)

                h, w = template.shape
                points = list(zip(*loc[::-1]))

                # (去重逻辑可以简化或暂时移除以调试)
                for pt in points:
                    match_center_x = pt[0] + w // 2
                    match_center_y = pt[1] + h // 2

                    anchor_x = match_center_x - relative_pos[0]
                    anchor_y = match_center_y - relative_pos[1]

                    all_matches.append({
                        'pos': (anchor_x, anchor_y),
                        'confidence': res[pt[1], pt[0]],
                        'match_center': (match_center_x, match_center_y),
                        'template_path': template_path,
                        'w': w, 'h': h
                    })

            if all_matches:
                # (去重逻辑)
                unique_anchors = {}
                for match in all_matches:
                    pos_key = (round(match['pos'][0] / 20), round(match['pos'][1] / 20))
                    if pos_key not in unique_anchors or match['confidence'] > unique_anchors[pos_key]['confidence']:
                        unique_anchors[pos_key] = match

                if unique_anchors:
                    self.recognition_results[actor_id] = list(unique_anchors.values())
                    self.logger('DEBUG', f"识别成功: '{actor.name}' -> 找到 {len(unique_anchors)} 个实例。")
