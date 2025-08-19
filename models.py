import os
import json
import uuid
import cv2

# ==============================================================================
# 模型层 (Model) - 负责管理数据结构
# ==============================================================================
class Actor:
    """代表一个'演员'，即一个视觉模板。包含其所有属性和图片。"""
    def __init__(self, name, actor_id=None, actor_type="template"):
        self.id = actor_id or str(uuid.uuid4())
        self.name = name
        self.actor_type = actor_type
        self.images = []  # 格式: [{'path': 'path/to/img.png', 'relative_pos': (x, y)}]
        self.threshold = 0.8
        self.global_anchor = (0, 0)
        self.reference_image = None
        self.pos = (0, 0)
        self.connections = []

        # 【核心修正】cv_images 现在是一个字典，key是图片路径
        self.cv_images = {}

    def add_image(self, img_path, relative_pos):
        for img_data in self.images:
            if img_data['path'] == img_path:
                img_data['relative_pos'] = relative_pos
                break
        else:
            self.images.append({'path': img_path, 'relative_pos': relative_pos})
        self.load_cv_images()

    def load_cv_images(self):
        """【修正版】从 self.images (字典列表) 加载图片到 self.cv_images (字典)"""
        self.cv_images = {} # 先清空
        for img_data in self.images:
            path = img_data['path']
            if os.path.exists(path):
                # Ensure the image is read in grayscale for template matching
                self.cv_images[path] = cv2.imread(path, 0)


class ActorRepository:
    """演员库，一个管理所有'演员'的仓库。负责增删改查及存取。"""
    def __init__(self, base_path='templates'):
        self.base_path = base_path
        self.actors = {}
        os.makedirs(self.base_path, exist_ok=True)
        self.load()

    def add_actor(self, name):
        actor = Actor(name)
        self.actors[actor.id] = actor
        return actor

    def get_actor(self, actor_id):
        return self.actors.get(actor_id)

    def get_all_actors(self):
        return list(self.actors.values())

    def save(self):
        data = {
            aid: {
                'id': a.id,
                'name': a.name,
                'actor_type': a.actor_type,
                'images': [{'path': os.path.basename(img['path']), 'relative_pos': img['relative_pos']} for img in a.images],
                'threshold': a.threshold,
                'global_anchor': a.global_anchor,
                'reference_image': os.path.basename(a.reference_image) if a.reference_image else None,
                'pos': a.pos,
                'connections': a.connections
            } for aid, a in self.actors.items()
        }
        try:
            with open(os.path.join(self.base_path, 'actors.json'), 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=4, ensure_ascii=False)
        except Exception as e:
            print(f"保存演员库失败: {e}")


    def load(self):
        """【升级版】兼容新旧两种 actors.json 数据格式"""
        path = os.path.join(self.base_path, 'actors.json')
        if not os.path.exists(path): return
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                for aid, a_data in data.items():
                    actor = Actor(a_data['name'], aid, a_data.get('actor_type', 'template'))

                    actor.images = []
                    images_data = a_data.get('images', [])
                    if images_data and isinstance(images_data[0], str):
                        print(f"检测到演员 '{actor.name}' 的旧版数据格式，将进行自动迁移。")
                        for img_path in images_data:
                            actor.images.append({
                                'path': os.path.join(self.base_path, os.path.basename(img_path)),
                                'relative_pos': (0, 0)
                            })
                    elif images_data and isinstance(images_data[0], dict):
                        for img_data in images_data:
                            actor.images.append({
                                'path': os.path.join(self.base_path, img_data['path']),
                                'relative_pos': tuple(img_data['relative_pos'])
                            })

                    actor.threshold = a_data.get('threshold', 0.8)
                    actor.global_anchor = tuple(a_data.get('global_anchor', (0,0)))
                    ref_img_path = a_data.get('reference_image')
                    actor.reference_image = os.path.join(self.base_path, ref_img_path) if ref_img_path else None
                    actor.pos = tuple(a_data.get('pos', (0, 0)))
                    actor.connections = a_data.get('connections', [])

                    actor.load_cv_images()
                    self.actors[actor.id] = actor

            self.save()

        except Exception as e:
            print(f"加载演员库失败: {e}")

class ScriptNode:
    """所有剧本节点的基类"""
    node_type_colors = {"exec_flow": "white", "actor": "#e0a0f0", "position": "#f0f0a0", "number": "#a0f0a0", "bool": "#f0a0a0", "any": "cyan"}

    def __init__(self, name, x, y):
        self.id, self.name, self.x, self.y = str(uuid.uuid4()), name, x, y
        self.inputs, self.outputs = {}, {}
        self.width, self.height = 180, 80

    def add_pin(self, name, type, is_input=True, default_value=None):
        pin = {'name': name, 'type': type, 'value': default_value, 'connections': []}
        if is_input: self.inputs[name] = pin
        else: self.outputs[name] = pin
        self.height = max(80, 30 * (max(len(self.inputs), len(self.outputs)) + 1))

    def execute(self, director):
        raise NotImplementedError

class Script:
    """A class to hold script data, including nodes and connections."""
    def __init__(self):
        self.nodes, self.connections = {}, []

    def add_node(self, node):
        self.nodes[node.id] = node

    def add_connection(self, from_node, from_pin, to_node, to_pin):
        self.connections.append((from_node.id, from_pin, to_node.id, to_pin))

    def get_node(self, node_id):
        return self.nodes.get(node_id)

    def get_next_exec_node_id(self, node_id, exec_pin_name="▶"):
        for conn in self.connections:
            if conn[0] == node_id and conn[1] == exec_pin_name:
                return conn[2]
        return None
