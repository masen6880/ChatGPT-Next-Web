import time
import math
from models import ScriptNode

try:
    import pydirectinput
except (ImportError, OSError):
    print("警告: pydirectinput 未能加载。所有模拟输入节点将不可用。")
    pydirectinput = None

# ==============================================================================
# 节点库 (所有可用节点的定义) - 【终极原子版】
# ==============================================================================

# --- A. 触发器与元节点 ---

class OnTickNode(ScriptNode):
    node_description = "剧本的起点。每一帧都会从这里开始执行逻辑。"
    node_genealogy = "元节点 / 触发器"
    def __init__(self, x, y):
        super().__init__("On Tick", x, y)
        self.add_pin("▶", "exec_flow", is_input=False)
    def execute(self, director): pass

class BranchNode(ScriptNode):
    node_description = "逻辑分支。根据'Condition'的真假，决定执行'True'或'False'路径。"
    node_genealogy = "元节点 / 流程控制"
    def __init__(self, x, y):
        super().__init__("Branch (If)", x, y)
        self.add_pin("▶", "exec_flow")
        self.add_pin("Condition", "bool")
        self.add_pin("▶ True", "exec_flow", False)
        self.add_pin("▶ False", "exec_flow", False)
    def execute(self, director): pass

class SequenceNode(ScriptNode):
    node_description = "确保一系列操作按顺序执行。"
    node_genealogy = "元节点 / 流程控制"
    def __init__(self, x, y):
        super().__init__("Sequence", x, y)
        self.add_pin("▶", "exec_flow")
        self.add_pin("▶ Then 1", "exec_flow", False)
        self.add_pin("▶ Then 2", "exec_flow", False)
        self.add_pin("▶ Then 3", "exec_flow", False)
        self.height = 120
    def execute(self, director): pass

class WaitNode(ScriptNode):
    node_description = "暂停剧本执行指定的时间（秒）。"
    node_genealogy = "元节点 / 流程控制"
    def __init__(self, x, y):
        super().__init__("Wait", x, y)
        self.add_pin("▶", "exec_flow")
        self.add_pin("Seconds", "number", default_value=1.0)
        self.add_pin("▶", "exec_flow", False)
    def execute(self, director):
        seconds = self.inputs['Seconds'].get('value', 1.0)
        if isinstance(seconds, (int, float)) and seconds > 0:
            director.logger('INFO', f"Wait: 等待 {seconds} 秒...")
            time.sleep(seconds)

# --- B. 感知原子 ---

class QueryActorsNode(ScriptNode):
    node_description = "【核心感知】查找所有符合条件的演员，并提供丰富的空间查询结果。"
    node_genealogy = "原子节点 / 感知"
    def __init__(self, x, y):
        super().__init__("Query Actors", x, y)
        self.add_pin("Actor Type", "actor")
        self.add_pin("Is Visible", "bool", False)
        self.add_pin("Position List", "any", False)
        self.add_pin("Nearest", "position", False)
        self.add_pin("Leftmost", "position", False)
        self.add_pin("Rightmost", "position", False)
        self.add_pin("Topmost", "position", False)
        self.add_pin("Bottommost", "position", False)
        self.add_pin("Count", "number", False)
        self.height = 270

    def execute(self, director):
        actor_id = self.inputs['Actor Type'].get('value')
        results = director.recognition_results.get(actor_id, [])

        self.outputs['Is Visible']['value'] = bool(results)
        self.outputs['Count']['value'] = len(results)

        if not results:
            self.outputs['Position List']['value'] = []
            self.outputs['Nearest']['value'] = None
            self.outputs['Leftmost']['value'] = None
            self.outputs['Rightmost']['value'] = None
            self.outputs['Topmost']['value'] = None
            self.outputs['Bottommost']['value'] = None
            return

        positions = [r['pos'] for r in results]
        self.outputs['Position List']['value'] = positions

        if director.app.player_actor_id:
            player_results = director.recognition_results.get(director.app.player_actor_id, [])
            if player_results:
                player_pos = player_results[0]['pos']
                self.outputs['Nearest']['value'] = min(positions, key=lambda p: (p[0] - player_pos[0])**2 + (p[1] - player_pos[1])**2)

        self.outputs['Leftmost']['value'] = min(positions, key=lambda p: p[0])
        self.outputs['Rightmost']['value'] = max(positions, key=lambda p: p[0])
        self.outputs['Topmost']['value'] = min(positions, key=lambda p: p[1])
        self.outputs['Bottommost']['value'] = max(positions, key=lambda p: p[1])

# --- C. 动作原子 ---

class PressKeyNode(ScriptNode):
    node_description = "模拟一次完整的按键（按下并立即弹起）。"
    node_genealogy = "原子节点 / 动作"
    def __init__(self, x, y):
        super().__init__("Press Key", x, y)
        self.add_pin("▶", "exec_flow")
        self.add_pin("Key", "any", default_value='x')
        self.add_pin("▶", "exec_flow", False)
    def execute(self, director):
        if not pydirectinput:
            director.logger('WARN', "PyDirectInput不可用，无法执行 Press Key")
            return
        key = self.inputs['Key'].get('value')
        if key:
            director.logger('ACTION', f"Keyboard: 按下按键 '{key}'")
            pydirectinput.press(key)

class HoldKeyNode(ScriptNode):
    node_description = "模拟【按住】一个键不放。需要配合'Release Key'使用。"
    node_genealogy = "原子节点 / 动作"
    def __init__(self, x, y):
        super().__init__("Hold Key", x, y)
        self.add_pin("▶", "exec_flow")
        self.add_pin("Key", "any", default_value='right')
        self.add_pin("▶", "exec_flow", False)
    def execute(self, director):
        if not pydirectinput:
            director.logger('WARN', "PyDirectInput不可用，无法执行 Hold Key")
            return
        key = self.inputs['Key'].get('value')
        if key:
            director.logger('ACTION', f"Keyboard: 按住按键 '{key}'")
            pydirectinput.keyDown(key)

class ReleaseKeyNode(ScriptNode):
    node_description = "模拟【松开】一个之前被按住的键。"
    node_genealogy = "原子节点 / 动作"
    def __init__(self, x, y):
        super().__init__("Release Key", x, y)
        self.add_pin("▶", "exec_flow")
        self.add_pin("Key", "any", default_value='right')
        self.add_pin("▶", "exec_flow", False)
    def execute(self, director):
        if not pydirectinput:
            director.logger('WARN', "PyDirectInput不可用，无法执行 Release Key")
            return
        key = self.inputs['Key'].get('value')
        if key:
            director.logger('ACTION', f"Keyboard: 松开按键 '{key}'")
            pydirectinput.keyUp(key)

class MoveMouseNode(ScriptNode):
    node_description = "将鼠标指针移动到游戏窗口内的一个坐标。"
    node_genealogy = "原子节点 / 动作"
    def __init__(self, x, y):
        super().__init__("Move Mouse", x, y)
        self.add_pin("▶", "exec_flow")
        self.add_pin("Position", "position")
        self.add_pin("▶", "exec_flow", False)
    def execute(self, director):
        if not pydirectinput:
            director.logger('WARN', "PyDirectInput不可用，无法执行 Move Mouse")
            return
        pos = self.inputs['Position'].get('value')
        if pos and director.game_window_rect:
            screen_x = director.game_window_rect['left'] + pos[0]
            screen_y = director.game_window_rect['top'] + pos[1]
            director.logger('ACTION', f"Mouse: 移动到窗口坐标 {pos} (屏幕坐标 {screen_x, screen_y})")
            pydirectinput.moveTo(screen_x, screen_y, duration=0.1)

class MouseClickNode(ScriptNode):
    node_description = "在鼠标【当前位置】执行一次点击。通常配合'Move Mouse'使用。"
    node_genealogy = "原子节点 / 动作"
    def __init__(self, x, y):
        super().__init__("Mouse Click", x, y)
        self.add_pin("▶", "exec_flow")
        self.add_pin("Button", "any", default_value='left')
        self.add_pin("▶", "exec_flow", False)
    def execute(self, director):
        if not pydirectinput:
            director.logger('WARN', "PyDirectInput不可用，无法执行 Mouse Click")
            return
        button = self.inputs['Button'].get('value', 'left')
        director.logger('ACTION', f"Mouse: 单击 {button} 键")
        pydirectinput.click(button=button)

class TypeTextNode(ScriptNode):
    node_description = "模拟键盘输入一串文本。请确保输入框已被激活。"
    node_genealogy = "原子节点 / 动作"
    def __init__(self, x, y):
        super().__init__("Type Text", x, y)
        self.add_pin("▶", "exec_flow")
        self.add_pin("Text", "any", default_value="Hello")
        self.add_pin("▶", "exec_flow", False)
    def execute(self, director):
        if not pydirectinput:
            director.logger('WARN', "PyDirectInput不可用，无法执行 Type Text")
            return
        text = self.inputs['Text'].get('value')
        if text:
            director.logger('ACTION', f"Keyboard: 输入文本 '{text}'")
            pydirectinput.typewrite(text, interval=0.05)

# --- D. 数学与逻辑原子 ---

class CompareNode(ScriptNode):
    node_description = "比较两个数字的大小 (A > B)。"
    node_genealogy = "原子节点 / 逻辑"
    def __init__(self, x, y):
        super().__init__("Compare >", x, y)
        self.add_pin("A", "number")
        self.add_pin("B", "number", default_value=50)
        self.add_pin("Result", "bool", False)
    def execute(self, director):
        a, b = self.inputs['A'].get('value'), self.inputs['B'].get('value')
        result = a is not None and b is not None and a > b
        self.outputs['Result']['value'] = result

class DistanceNode(ScriptNode):
    node_description = "计算两个坐标点之间的直线距离。"
    node_genealogy = "原子节点 / 计算"
    def __init__(self, x, y):
        super().__init__("Distance Between", x, y)
        self.add_pin("A", "position")
        self.add_pin("B", "position")
        self.add_pin("Distance", "number", False)
    def execute(self, director):
        a, b = self.inputs['A'].get('value'), self.inputs['B'].get('value')
        distance = math.sqrt((a[0]-b[0])**2 + (a[1]-b[1])**2) if a and b else None
        self.outputs['Distance']['value'] = distance

class GetActorInfoNode(ScriptNode):
    node_description = "【已废弃】请使用更强大的'Query Actors'节点。"
    node_genealogy = "原子节点 / 感知"
    def __init__(self, x, y):
        super().__init__("Get Actor Info", x, y)
        self.add_pin("Actor", "actor")
        self.add_pin("Position", "position", False)
        self.add_pin("Is Visible", "bool", False)
    def execute(self, director):
        # 保持旧逻辑以兼容
        actor_id = self.inputs['Actor'].get('value')
        result_list = director.recognition_results.get(actor_id)
        if result_list:
            first_result = result_list[0]
            self.outputs['Is Visible']['value'] = True
            self.outputs['Position']['value'] = first_result['pos']
        else:
            self.outputs['Is Visible']['value'] = False
            self.outputs['Position']['value'] = None

class GetCoordinateValueNode(ScriptNode):
    node_description = "从一个位置坐标中，提取出单独的X或Y值。"
    node_genealogy = "原子节点 / 数据"
    def __init__(self, x, y):
        super().__init__("Get Coordinate Value", x, y)
        self.add_pin("Position", "position")
        self.add_pin("Axis", "any", default_value='x') # 可在属性面板设为 'x' 或 'y'
        self.add_pin("Value", "number", False)
        self.height = 100

    def execute(self, director):
        pos = self.inputs['Position'].get('value')
        axis = self.inputs['Axis'].get('value', 'x').lower()
        if pos:
            self.outputs['Value']['value'] = pos[0] if axis == 'x' else pos[1]
        else:
            self.outputs['Value']['value'] = None

NODE_TYPES = {
    # 触发器
    "On Tick": OnTickNode,
    # 感知
    "Query Actors": QueryActorsNode,
    "Get Actor Info": GetActorInfoNode, # 保留旧节点以兼容
    # 动作
    "Press Key": PressKeyNode,
    "Hold Key": HoldKeyNode,
    "Release Key": ReleaseKeyNode,
    "Move Mouse": MoveMouseNode,
    "Mouse Click": MouseClickNode,
    "Type Text": TypeTextNode,
    "Wait": WaitNode,
    "Get Coordinate Value": GetCoordinateValueNode,
    # 逻辑 & 流程
    "Branch (If)": BranchNode,
    "Sequence": SequenceNode,
    "Compare >": CompareNode,
    "Distance Between": DistanceNode,
}
