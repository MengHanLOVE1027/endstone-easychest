import os
import json
import uuid
import time
import math
import logging
from pathlib import Path
from threading import Lock
from datetime import datetime
from dataclasses import dataclass, asdict, field
from typing import Optional, List, Dict, Any

from endstone.plugin import Plugin
from endstone.event import event_handler
from endstone.event import PlayerInteractEvent, PlayerJoinEvent, BlockBreakEvent, BlockPlaceEvent
from endstone.form import ActionForm, ModalForm
from endstone.scoreboard import Scoreboard, Criteria, DisplaySlot

plugin_name = "EasyChest"
plugin_name_smallest = "easychest"
plugin_description = "一个基于 EndStone 的箱子锁插件 - 支持商店、回收等功能"
plugin_version = "0.2.0"
plugin_author = ["梦涵LOVE"]
plugin_website = "https://github.com/MengHanLOVE1027/endstone-easychest"

plugin_full_name = plugin_name + " v" + plugin_version

plugin_path = Path(f"./plugins/{plugin_name}")
plugin_data_path = plugin_path / "data"
plugin_config_path = plugin_path / "config" / f"{plugin_name}.json"

print_lock = Lock()

log_dir = Path(f"./logs/{plugin_name}")
if not log_dir.exists():
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass

log_file = log_dir / f"{plugin_name_smallest}_{datetime.now().strftime('%Y%m%d')}.log"
logger = logging.getLogger(plugin_name)
logger.setLevel(logging.DEBUG)

try:
    file_handler = logging.FileHandler(log_file, encoding='utf-8')
    file_handler.setLevel(logging.DEBUG)
    file_formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    file_handler.setFormatter(file_formatter)
    logger.addHandler(file_handler)
except Exception:
    pass

def plugin_print(text, level="INFO"):
    level_colors = {
        "DEBUG": "\x1b[36m",
        "INFO": "\x1b[37m",
        "WARNING": "\x1b[33m",
        "ERROR": "\x1b[31m",
        "SUCCESS": "\x1b[32m"
    }
    level_color = level_colors.get(level, "\x1b[37m")
    logger_head = f"[\x1b[96m{plugin_name}\x1b[0m] [{level_color}{level}\x1b[0m] "
    with print_lock:
        print(logger_head + str(text))
    log_level_map = {
        "DEBUG": logging.DEBUG,
        "INFO": logging.INFO,
        "WARNING": logging.WARNING,
        "ERROR": logging.ERROR,
        "SUCCESS": logging.INFO
    }
    log_level = log_level_map.get(level, logging.INFO)
    logger.log(log_level, str(text))
    return True

if not plugin_path.exists():
    os.makedirs(plugin_path, exist_ok=True)
if not plugin_data_path.exists():
    os.makedirs(plugin_data_path, exist_ok=True)

@dataclass
class ShopItem:
    item_id: str
    item_type: str
    item_name: str
    amount: int
    price: int
    lore: List[str] = field(default_factory=list)
    is_infinite: bool = False
    nbt_data: Optional[Dict[str, Any]] = None

@dataclass
class RecycleListing:
    listing_id: str
    item_type: str
    item_name: str
    amount: int
    requester: str
    price: int
    status: str  # pending, accepted, rejected, completed, cancelled
    created_time: float

@dataclass
class LockedChest:
    chest_id: str
    owner: str
    x: int
    y: int
    z: int
    x2: int
    y2: int
    z2: int
    world: str
    created_time: float
    shared_with: List[str] = field(default_factory=list)
    # Shop features
    is_shop: bool = False
    shop_items: List[ShopItem] = field(default_factory=list)
    # Recycle features
    is_recycle: bool = False
    recycle_listings: List[RecycleListing] = field(default_factory=list)
    max_recycle_listings: int = 3
    # OP features
    infinite_stock: bool = False

class DatabaseManager:
    def __init__(self, data_path: Path):
        self.data_path = data_path
        self.data_path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = Lock()
        self.chests: List[LockedChest] = []
        self.chest_index: Dict[str, LockedChest] = {}
        self._load_data()

    def _chest_key(self, x: int, y: int, z: int, world: str) -> str:
        return f"{world}:{x}:{y}:{z}"

    def _rebuild_index(self):
        self.chest_index = {}
        for chest in self.chests:
            self.chest_index[self._chest_key(chest.x, chest.y, chest.z, chest.world)] = chest
            self.chest_index[self._chest_key(chest.x2, chest.y2, chest.z2, chest.world)] = chest

    def _load_data(self):
        if self.data_path.exists():
            try:
                with open(self.data_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    self.chests = []
                    for item in data.get("chests", []):
                        if "x2" not in item:
                            item["x2"] = item["x"]
                            item["y2"] = item["y"]
                            item["z2"] = item["z"]
                        if "shared_with" not in item:
                            item["shared_with"] = []
                        # Handle shop items
                        if "shop_items" not in item:
                            item["shop_items"] = []
                        else:
                            item["shop_items"] = [ShopItem(**si) for si in item["shop_items"]]
                        # Handle recycle listings
                        if "recycle_listings" not in item:
                            item["recycle_listings"] = []
                        else:
                            item["recycle_listings"] = [RecycleListing(**rl) for rl in item["recycle_listings"]]
                        # Default values
                        if "is_shop" not in item:
                            item["is_shop"] = False
                        if "is_recycle" not in item:
                            item["is_recycle"] = False
                        if "max_recycle_listings" not in item:
                            item["max_recycle_listings"] = 3
                        if "infinite_stock" not in item:
                            item["infinite_stock"] = False
                        self.chests.append(LockedChest(**item))
                    self._rebuild_index()
            except Exception as e:
                plugin_print(f"加载数据失败: {e}", "ERROR")
                self.chests = []
                self._rebuild_index()
        else:
            self.chests = []
            self._rebuild_index()
            self._save_data()

    def _save_data(self):
        try:
            with open(self.data_path, 'w', encoding='utf-8') as f:
                json.dump({"chests": [asdict(chest) for chest in self.chests]}, f, indent=4, ensure_ascii=False)
        except Exception as e:
            plugin_print(f"保存数据失败: {e}", "ERROR")

    def lock_chest(self, chest: LockedChest) -> bool:
        try:
            with self.lock:
                self.chests.append(chest)
                self._rebuild_index()
                self._save_data()
            return True
        except Exception as e:
            plugin_print(f"锁定箱子失败: {e}", "ERROR")
            return False

    def unlock_chest(self, chest_id: str) -> bool:
        try:
            with self.lock:
                self.chests = [c for c in self.chests if c.chest_id != chest_id]
                self._rebuild_index()
                self._save_data()
            return True
        except Exception as e:
            plugin_print(f"解锁箱子失败: {e}", "ERROR")
            return False

    def get_chest(self, x: int, y: int, z: int, world: str) -> Optional[LockedChest]:
        return self.chest_index.get(self._chest_key(x, y, z, world))

    def get_chest_by_id(self, chest_id: str) -> Optional[LockedChest]:
        for chest in self.chests:
            if chest.chest_id == chest_id:
                return chest
        return None

    def get_player_chests(self, owner: str) -> List[LockedChest]:
        return [chest for chest in self.chests if chest.owner == owner]

    def share_chest(self, chest_id: str, player_name: str) -> bool:
        try:
            with self.lock:
                for chest in self.chests:
                    if chest.chest_id == chest_id:
                        if player_name not in chest.shared_with:
                            chest.shared_with.append(player_name)
                            self._save_data()
                        return True
            return False
        except Exception as e:
            plugin_print(f"共享箱子失败: {e}", "ERROR")
            return False

    def unshare_chest(self, chest_id: str, player_name: str) -> bool:
        try:
            with self.lock:
                for chest in self.chests:
                    if chest.chest_id == chest_id:
                        if player_name in chest.shared_with:
                            chest.shared_with.remove(player_name)
                            self._save_data()
                        return True
            return False
        except Exception as e:
            plugin_print(f"取消共享箱子失败: {e}", "ERROR")
            return False

    # Shop methods
    def set_shop_mode(self, chest_id: str, is_shop: bool) -> bool:
        try:
            with self.lock:
                for chest in self.chests:
                    if chest.chest_id == chest_id:
                        chest.is_shop = is_shop
                        if is_shop:
                            chest.is_recycle = False
                        self._save_data()
                        return True
            return False
        except Exception as e:
            plugin_print(f"设置商店模式失败: {e}", "ERROR")
            return False

    def set_recycle_mode(self, chest_id: str, is_recycle: bool) -> bool:
        try:
            with self.lock:
                for chest in self.chests:
                    if chest.chest_id == chest_id:
                        chest.is_recycle = is_recycle
                        if is_recycle:
                            chest.is_shop = False
                        self._save_data()
                        return True
            return False
        except Exception as e:
            plugin_print(f"设置回收模式失败: {e}", "ERROR")
            return False

    def add_shop_item(self, chest_id: str, item: ShopItem) -> bool:
        try:
            with self.lock:
                for chest in self.chests:
                    if chest.chest_id == chest_id:
                        chest.shop_items.append(item)
                        self._save_data()
                        return True
            return False
        except Exception as e:
            plugin_print(f"添加商品失败: {e}", "ERROR")
            return False

    def remove_shop_item(self, chest_id: str, item_id: str) -> bool:
        try:
            with self.lock:
                for chest in self.chests:
                    if chest.chest_id == chest_id:
                        chest.shop_items = [i for i in chest.shop_items if i.item_id != item_id]
                        self._save_data()
                        return True
            return False
        except Exception as e:
            plugin_print(f"移除商品失败: {e}", "ERROR")
            return False

    def update_shop_item_price(self, chest_id: str, item_id: str, new_price: int) -> bool:
        try:
            with self.lock:
                for chest in self.chests:
                    if chest.chest_id == chest_id:
                        for item in chest.shop_items:
                            if item.item_id == item_id:
                                item.price = new_price
                                self._save_data()
                                return True
            return False
        except Exception as e:
            plugin_print(f"更新商品价格失败: {e}", "ERROR")
            return False

    def decrease_shop_item_stock(self, chest_id: str, item_id: str) -> bool:
        try:
            with self.lock:
                for chest in self.chests:
                    if chest.chest_id == chest_id:
                        if chest.infinite_stock:
                            return True
                        for item in chest.shop_items:
                            if item.item_id == item_id:
                                item.amount -= 1
                                if item.amount <= 0:
                                    chest.shop_items.remove(item)
                                self._save_data()
                                return True
            return False
        except Exception as e:
            plugin_print(f"减少库存失败: {e}", "ERROR")
            return False

    # Recycle methods
    def add_recycle_listing(self, chest_id: str, listing: RecycleListing) -> bool:
        try:
            with self.lock:
                for chest in self.chests:
                    if chest.chest_id == chest_id:
                        if len(chest.recycle_listings) >= chest.max_recycle_listings:
                            return False
                        chest.recycle_listings.append(listing)
                        self._save_data()
                        return True
            return False
        except Exception as e:
            plugin_print(f"添加回收委托失败: {e}", "ERROR")
            return False

    def update_recycle_status(self, chest_id: str, listing_id: str, status: str) -> bool:
        try:
            with self.lock:
                for chest in self.chests:
                    if chest.chest_id == chest_id:
                        for listing in chest.recycle_listings:
                            if listing.listing_id == listing_id:
                                listing.status = status
                                self._save_data()
                                return True
            return False
        except Exception as e:
            plugin_print(f"更新回收状态失败: {e}", "ERROR")
            return False

    def remove_recycle_listing(self, chest_id: str, listing_id: str) -> bool:
        try:
            with self.lock:
                for chest in self.chests:
                    if chest.chest_id == chest_id:
                        chest.recycle_listings = [l for l in chest.recycle_listings if l.listing_id != listing_id]
                        self._save_data()
                        return True
            return False
        except Exception as e:
            plugin_print(f"移除回收委托失败: {e}", "ERROR")
            return False

    def set_infinite_stock(self, chest_id: str, infinite: bool) -> bool:
        try:
            with self.lock:
                for chest in self.chests:
                    if chest.chest_id == chest_id:
                        chest.infinite_stock = infinite
                        self._save_data()
                        return True
            return False
        except Exception as e:
            plugin_print(f"设置无限库存失败: {e}", "ERROR")
            return False

    def get_shop_chests(self) -> List[LockedChest]:
        return [chest for chest in self.chests if chest.is_shop]

    def get_recycle_chests(self) -> List[LockedChest]:
        return [chest for chest in self.chests if chest.is_recycle]

    def close(self):
        self._save_data()

class EconomyManager:
    def __init__(self, server, config):
        self.server = server
        self.scoreboard_name = config.get("moneyScoreboard", "money")
        self.scoreboard = None
        self.objective = None
        self.jsonmoney = None
        self._init_economy()
    
    def _init_economy(self):
        self.jsonmoney = self.server.plugin_manager.get_plugin('ye111566_jsonmoney')
        if self.jsonmoney:
            plugin_print("已连接到 jsonmoney 经济插件", "SUCCESS")
        else:
            plugin_print("未找到 jsonmoney，将使用计分板经济", "WARNING")
            self._init_scoreboard()
    
    def _init_scoreboard(self):
        try:
            self.scoreboard = self.server.scoreboard
            self.objective = self.scoreboard.get_objective(self.scoreboard_name)
            if not self.objective:
                self.objective = self.scoreboard.add_objective(
                    self.scoreboard_name,
                    Criteria.Type.DUMMY,
                    "§6金币"
                )
                self.objective.set_display(DisplaySlot.SIDE_BAR)
                plugin_print(f"已创建计分板: {self.scoreboard_name}", "SUCCESS")
        except Exception as e:
            plugin_print(f"初始化计分板失败: {e}", "ERROR")
    
    def get_money(self, player_name: str) -> int:
        if self.jsonmoney:
            return self.jsonmoney.get_money(player_name)
        try:
            if not self.objective:
                return 0
            score = self.objective.get_score(player_name)
            return score.value if score.is_score_set else 0
        except Exception as e:
            plugin_print(f"获取金钱失败: {e}", "ERROR")
            return 0
    
    def set_money(self, player_name: str, amount: int) -> bool:
        if self.jsonmoney:
            _, success = self.jsonmoney.set_money(player_name, amount)
            return success
        try:
            if not self.objective:
                return False
            score = self.objective.get_score(player_name)
            score.value = max(0, amount)
            return True
        except Exception as e:
            plugin_print(f"设置金钱失败: {e}", "ERROR")
            return False
    
    def add_money(self, player_name: str, amount: int) -> bool:
        if self.jsonmoney:
            return self.jsonmoney.change(player_name, amount)
        try:
            current = self.get_money(player_name)
            return self.set_money(player_name, current + amount)
        except Exception as e:
            plugin_print(f"增加金钱失败: {e}", "ERROR")
            return False
    
    def remove_money(self, player_name: str, amount: int) -> bool:
        if self.jsonmoney:
            return self.jsonmoney.change(player_name, -amount)
        try:
            current = self.get_money(player_name)
            if current < amount:
                return False
            return self.set_money(player_name, current - amount)
        except Exception as e:
            plugin_print(f"减少金钱失败: {e}", "ERROR")
            return False
    
    def has_money(self, player_name: str, amount: int) -> bool:
        return self.get_money(player_name) >= amount

class EasyChestPlugin(Plugin):
    api_version = "0.5"
    name = plugin_name_smallest
    full_name = plugin_full_name
    description = plugin_description
    version = plugin_version
    authors = plugin_author
    website = plugin_website

    commands = {
        "easychest": {
            "description": "EasyChest箱子锁/商店/回收管理",
            "usages": [
                "/easychest",
                "/easychest lock",
                "/easychest unlock",
                "/easychest shop",
                "/easychest recycle",
                "/easychest list",
                "/easychest menu",
                "/easychest reload"
            ],
            "permissions": ["easychest.command.use"],
            "aliases": ["ec"],
        },
    }

    permissions = {
        "easychest.command.use": {
            "description": "允许使用EasyChest基础命令",
            "default": "true",
        },
        "easychest.admin": {
            "description": "管理员权限",
            "default": "op",
        },
        "easychest.op": {
            "description": "OP功能(无限库存)",
            "default": "op",
        },
    }

    def __init__(self):
        super().__init__()
        self.plugin_config = {}
        self.db_manager = None
        self.economy_manager = None
        self.last_interaction = {}

    def on_load(self):
        plugin_print(f"{plugin_full_name} 正在加载...")
        self.load_config()
        self.init_database()
        plugin_print(f"{plugin_full_name} 已加载!", "SUCCESS")

    def on_enable(self):
        plugin_print(f"{plugin_full_name} 正在启用...")
        try:
            self.register_events(self)
            plugin_print("事件注册成功!", "SUCCESS")
        except Exception as e:
            plugin_print(f"事件注册失败: {e}", "ERROR")
        self.economy_manager = EconomyManager(self.server, self.plugin_config)
        plugin_print(f"{plugin_full_name} 已启用!", "SUCCESS")

    def on_disable(self):
        plugin_print(f"{plugin_full_name} 正在禁用...")
        if self.db_manager:
            self.db_manager.close()
        plugin_print(f"{plugin_full_name} 已禁用!", "SUCCESS")

    def load_config(self):
        try:
            if plugin_config_path.exists():
                with open(plugin_config_path, 'r', encoding='utf-8') as f:
                    self.plugin_config = json.load(f)
            else:
                self.create_default_config()
        except Exception as e:
            plugin_print(f"加载配置失败: {e}", "ERROR")
            self.create_default_config()

    def create_default_config(self):
        self.plugin_config = {
            "version": 2,
            "manageToolItem": "minecraft:stick",
            "maxChestsPerPlayer": 10,
            "moneyScoreboard": "money",
            "maxRecycleListings": 3,
            "defaultShopItem": "minecraft:clock",
        }
        self.save_config()

    def save_config(self):
        try:
            plugin_config_path.parent.mkdir(parents=True, exist_ok=True)
            with open(plugin_config_path, 'w', encoding='utf-8') as f:
                json.dump(self.plugin_config, f, indent=4, ensure_ascii=False)
        except Exception as e:
            plugin_print(f"保存配置失败: {e}", "ERROR")

    def init_database(self):
        try:
            data_path = plugin_data_path / "locked_chests.json"
            self.db_manager = DatabaseManager(data_path)
        except Exception as e:
            plugin_print(f"初始化数据失败: {e}", "ERROR")

    def check_cooldown(self, player: str, action: str, cooldown_ms: int) -> bool:
        key = f"{player}_{action}"
        current_time = time.time() * 1000
        if key in self.last_interaction:
            last_time = self.last_interaction[key]
            if current_time - last_time < cooldown_ms:
                return False
        self.last_interaction[key] = current_time
        return True

    def get_world_name(self, player_or_block):
        if hasattr(player_or_block, 'dimension') and player_or_block.dimension:
            return player_or_block.dimension.name
        if hasattr(player_or_block, 'location') and hasattr(player_or_block.location, 'dimension'):
            return player_or_block.location.dimension.name
        return "world"

    def get_double_chest_pos(self, block, x, y, z, world_name):
        for ax, ay, az in self.iter_adjacent_positions(x, y, z):
            adj_block = block.location.dimension.get_block_at(ax, ay, az) if hasattr(block, 'location') else None
            if adj_block and adj_block.type == "minecraft:chest":
                return ax, ay, az
        return None, None, None

    def iter_adjacent_positions(self, x, y, z):
        return [(x + 1, y, z), (x - 1, y, z), (x, y, z + 1), (x, y, z - 1)]

    def create_item_stack(self, item_type_id: str, amount: int, nbt_data=None):
        from endstone.inventory import ItemType, ItemStack

        item_type = ItemType.get(item_type_id)
        if not item_type:
            return None

        item_stack = ItemStack(str(item_type), amount)
        if nbt_data:
            try:
                from endstone.nbt import CompoundTag
                if isinstance(nbt_data, dict):
                    item_stack.nbt = CompoundTag(nbt_data)
            except Exception as e:
                plugin_print(f"应用NBT失败: {e}", "DEBUG")
        return item_stack

    @event_handler
    def on_player_interact(self, event: PlayerInteractEvent):
        player = event.player
        if not player or not player.has_permission("easychest.command.use"):
            return

        block = event.block
        if not block or block.type != "minecraft:chest":
            return

        world_name = self.get_world_name(block)
        x, y, z = block.x, block.y, block.z

        chest_data = self.db_manager.get_chest(x, y, z, world_name)

        if chest_data is None:
            x2, y2, z2 = self.get_double_chest_pos(block, x, y, z, world_name)
            if x2 is not None:
                chest_data = self.db_manager.get_chest(x2, y2, z2, world_name)

        manage_tool = self.plugin_config.get("manageToolItem", "minecraft:stick")
        inventory = player.inventory
        holding_item = getattr(inventory, 'hand_slot', None) or getattr(inventory, 'item_in_main_hand', None)
        is_holding_tool = holding_item and holding_item.type.id == manage_tool

        if event.action == PlayerInteractEvent.Action.RIGHT_CLICK_BLOCK:
            if chest_data and chest_data.is_shop:
                self._show_shop_items(player, chest_data)
                return
            
            if chest_data and chest_data.is_recycle:
                self._show_recycle_menu(player, chest_data)
                return
            
            if chest_data:
                if player.name != chest_data.owner and player.name not in chest_data.shared_with and not player.has_permission("easychest.admin"):
                    player.send_message(f"§c这个箱子已经被 §e{chest_data.owner} §c上锁了!")
                    event.is_cancelled = True
                    return

        if event.action == PlayerInteractEvent.Action.LEFT_CLICK_BLOCK:
            if not player.is_sneaking or not is_holding_tool:
                return

            debounce = self.plugin_config.get("debounceIntervalMs", 500)
            if not self.check_cooldown(player.name, f"chest_{x}_{y}_{z}", debounce):
                return

            x2, y2, z2 = self.get_double_chest_pos(block, x, y, z, world_name)
            if x2 is not None:
                self.show_double_chest_menu(player, x, y, z, x2, y2, z2, world_name, chest_data)
            else:
                self.show_locked_chest_menu(player, x, y, z, world_name, chest_data)

            event.is_cancelled = True

    def show_locked_chest_menu(self, player, x, y, z, world_name, chest_data):
        player_name = player.name
        is_owner = chest_data and (player_name == chest_data.owner or player.has_permission("easychest.admin"))
        is_shared = chest_data and (player_name in chest_data.shared_with)

        form = ActionForm()
        form.title = "§6§l箱子菜单"
        form.content = f"§7位置: §f{x}, {y}, {z}\n\n"

        if chest_data is None:
            form.content += "§7这个箱子没有被锁定\n\n"
            form.add_button("§a锁定箱子")
            form.add_button("关闭")
        elif chest_data.is_shop:
            form.content += f"§7类型: §a商店\n"
            form.content += f"§7锁定者: §f{chest_data.owner}\n\n"
            form.add_button("§e进入商店")
            if is_owner:
                form.add_button("§c取消商店")
            form.add_button("关闭")
        elif chest_data.is_recycle:
            form.content += f"§7类型: §e回收箱\n"
            form.content += f"§7锁定者: §f{chest_data.owner}\n\n"
            form.add_button("§e进入回收箱")
            if is_owner:
                form.add_button("§c取消回收箱")
            form.add_button("关闭")
        else:
            form.content += f"§7锁定者: §f{chest_data.owner}\n"
            if chest_data.shared_with:
                form.content += f"§7共享给: §f{', '.join(chest_data.shared_with)}\n"
            form.content += "§7状态: §c已锁定\n\n"
            if is_owner:
                form.add_button("§e添加共享玩家")
                form.add_button("§6查看/移除共享")
                form.add_button("§a设置为商店")
                form.add_button("§b设置为回收箱")
                form.add_button("§c解锁箱子")
            form.add_button("关闭")

        chest_id = chest_data.chest_id if chest_data else None
        is_unlocked = chest_data is None

        def on_submit(player, idx):
            if idx is None:
                return
            if is_unlocked:
                if idx == 0:
                    self.lock_chest(player, x, y, z, world_name)
            elif chest_data and chest_data.is_shop:
                if idx == 0:
                    self._show_shop_items(player, chest_data)
                elif is_owner and idx == 1:
                    self._cancel_shop(player, chest_data)
                elif (is_owner and idx == 2) or (not is_owner and idx == 1):
                    pass
            elif chest_data and chest_data.is_recycle:
                if idx == 0:
                    self._show_recycle_menu(player, chest_data)
                elif is_owner and idx == 1:
                    self._cancel_recycle(player, chest_data)
                elif (is_owner and idx == 2) or (not is_owner and idx == 1):
                    pass
            else:
                if is_owner:
                    if idx == 0:
                        self.prompt_share_player(player, chest_id, x, y, z, x, y, z, world_name, False)
                    elif idx == 1:
                        self.show_manage_shared_menu(player, chest_id, x, y, z, x, y, z, world_name)
                    elif idx == 2:
                        self.db_manager.set_shop_mode(chest_id, True)
                        player.send_message("§a已设置为商店!")
                    elif idx == 3:
                        self.db_manager.set_recycle_mode(chest_id, True)
                        player.send_message("§a已设置为回收箱!")
                    elif idx == 4:
                        self.unlock_chest(player, chest_id)
                    elif idx == 5:
                        pass
                elif idx == (0 if not is_owner else -1):
                    pass

        form.on_submit = on_submit
        player.send_form(form)

    def _cancel_recycle(self, player, chest):
        self.db_manager.set_recycle_mode(chest.chest_id, False)
        chest.is_recycle = False
        chest.recycle_listings = []
        self.db_manager._save_data()
        player.send_message("§a回收箱已取消!")

    def show_double_chest_menu(self, player, x1, y1, z1, x2, y2, z2, world_name, chest_data):
        player_name = player.name
        is_owner = chest_data and (player_name == chest_data.owner or player.has_permission("easychest.admin"))

        form = ActionForm()
        form.title = "§6§l大箱子菜单"
        form.content = f"§7位置: §f{x1}, {y1}, {z1} | {x2}, {y2}, {z2}\n\n"

        if chest_data is None:
            form.content += "§7这个大箱子没有被锁定\n\n"
            form.add_button("§a锁定大箱子")
            form.add_button("关闭")
        elif chest_data.is_shop:
            form.content += f"§7类型: §a商店\n"
            form.content += f"§7锁定者: §f{chest_data.owner}\n\n"
            form.add_button("§e进入商店")
            if is_owner:
                form.add_button("§c取消商店")
            form.add_button("关闭")
        elif chest_data.is_recycle:
            form.content += f"§7类型: §e回收箱\n"
            form.content += f"§7锁定者: §f{chest_data.owner}\n\n"
            form.add_button("§e进入回收箱")
            if is_owner:
                form.add_button("§c取消回收箱")
            form.add_button("关闭")
        else:
            form.content += f"§7锁定者: §f{chest_data.owner}\n"
            if chest_data.shared_with:
                form.content += f"§7共享给: §f{', '.join(chest_data.shared_with)}\n"
            form.content += "§7状态: §c已锁定\n\n"
            if is_owner:
                form.add_button("§e添加共享玩家")
                form.add_button("§6查看/移除共享")
                form.add_button("§a设置为商店")
                form.add_button("§b设置为回收箱")
                form.add_button("§c解锁大箱子")
            form.add_button("关闭")

        chest_id = chest_data.chest_id if chest_data else None
        is_unlocked = chest_data is None

        def on_submit(player, idx):
            if idx is None:
                return
            if is_unlocked:
                if idx == 0:
                    self.lock_double_chest(player, x1, y1, z1, x2, y2, z2, world_name)
            elif chest_data and chest_data.is_shop:
                if idx == 0:
                    self._show_shop_items(player, chest_data)
                elif is_owner and idx == 1:
                    self._cancel_shop(player, chest_data)
                elif (is_owner and idx == 2) or (not is_owner and idx == 1):
                    pass
            elif chest_data and chest_data.is_recycle:
                if idx == 0:
                    self._show_recycle_menu(player, chest_data)
                elif is_owner and idx == 1:
                    self._cancel_recycle(player, chest_data)
                elif (is_owner and idx == 2) or (not is_owner and idx == 1):
                    pass
            else:
                if is_owner:
                    if idx == 0:
                        self.prompt_share_player(player, chest_id, x1, y1, z1, x2, y2, z2, world_name, True)
                    elif idx == 1:
                        self.show_manage_shared_menu(player, chest_id, x1, y1, z1, x2, y2, z2, world_name)
                    elif idx == 2:
                        self.db_manager.set_shop_mode(chest_id, True)
                        player.send_message("§a已设置为商店!")
                    elif idx == 3:
                        self.db_manager.set_recycle_mode(chest_id, True)
                        player.send_message("§a已设置为回收箱!")
                    elif idx == 4:
                        self.unlock_chest(player, chest_id)
                    elif idx == 5:
                        pass
                elif idx == (0 if not is_owner else -1):
                    pass

        form.on_submit = on_submit
        player.send_form(form)

    def unlock_chest(self, player, chest_id):
        if self.db_manager.unlock_chest(chest_id):
            player.send_message("§a箱子解锁成功!")
        else:
            player.send_message("§c解锁箱子失败!")

    def prompt_share_player(self, player, chest_id, x1, y1, z1, x2, y2, z2, world_name, is_double):
        from endstone.form import ModalForm, TextInput
        
        def on_submit(player, responses):
            if responses is None:
                return
            player_name = responses[0]
            if player_name and player_name.strip():
                player_name = player_name.strip()
                if player_name == player.name:
                    player.send_message("§c你不能将自己设为共享玩家!")
                    return
                if self.db_manager.share_chest(chest_id, player_name):
                    player.send_message(f"§a已添加 §e{player_name} §a为共享玩家!")
                else:
                    player.send_message("§c添加共享玩家失败!")
            else:
                player.send_message("§c请输入玩家名称!")
        
        form = ModalForm()
        form.title = "§6§l添加共享玩家"
        form.add_control(TextInput("§7请输入要共享的玩家名称:", placeholder=""))
        form.on_submit = on_submit
        player.send_form(form)

    def show_manage_shared_menu(self, player, chest_id, x1, y1, z1, x2, y2, z2, world_name):
        chest_data = self.db_manager.get_chest_by_id(chest_id)
        if not chest_data:
            player.send_message("§c箱子数据不存在!")
            return
        
        form = ActionForm()
        form.title = "§6§l管理共享玩家"
        
        if not chest_data.shared_with:
            form.content = "§7当前没有共享玩家\n\n"
            form.add_button("返回")
        else:
            form.content = f"§7共享玩家列表:\n\n"
            for name in chest_data.shared_with:
                form.content += f"§f- §e{name}\n"
            form.content += "\n\n"
            for name in chest_data.shared_with:
                form.add_button(f"§c移除 {name}")
            form.add_button("返回")

        def on_submit(player, idx):
            if idx is None:
                return
            if not chest_data.shared_with:
                return
            if idx < len(chest_data.shared_with):
                player_name = chest_data.shared_with[idx]
                if self.db_manager.unshare_chest(chest_id, player_name):
                    player.send_message(f"§a已移除 §e{player_name} §a的共享权限!")
                else:
                    player.send_message("§c移除共享失败!")
            elif idx == len(chest_data.shared_with):
                pass

        form.on_submit = on_submit
        player.send_form(form)

    def lock_chest(self, player, x, y, z, world_name):
        max_chests = self.plugin_config.get("maxChestsPerPlayer", 10)
        player_chests = self.db_manager.get_player_chests(player.name)
        if len(player_chests) >= max_chests:
            player.send_message(f"§c你最多只能锁定 {max_chests} 个箱子!")
            return

        chest_id = str(uuid.uuid4())
        chest = LockedChest(
            chest_id=chest_id,
            owner=player.name,
            x=x, y=y, z=z,
            x2=x, y2=y, z2=z,
            world=world_name,
            created_time=time.time(),
            shared_with=[]
        )

        if self.db_manager.lock_chest(chest):
            player.send_message(f"§a箱子锁定成功! 位置: {x}, {y}, {z}")
        else:
            player.send_message("§c锁定箱子失败!")

    def lock_double_chest(self, player, x1, y1, z1, x2, y2, z2, world_name):
        max_chests = self.plugin_config.get("maxChestsPerPlayer", 10)
        player_chests = self.db_manager.get_player_chests(player.name)
        if len(player_chests) >= max_chests:
            player.send_message(f"§c你最多只能锁定 {max_chests} 个箱子!")
            return

        chest_id = str(uuid.uuid4())
        chest = LockedChest(
            chest_id=chest_id,
            owner=player.name,
            x=x1, y=y1, z=z1,
            x2=x2, y2=y2, z2=z2,
            world=world_name,
            created_time=time.time(),
            shared_with=[]
        )

        if self.db_manager.lock_chest(chest):
            player.send_message(f"§a大箱子锁定成功!")
        else:
            player.send_message("§c锁定箱子失败!")

    @event_handler
    def on_block_break(self, event: BlockBreakEvent):
        player = event.player
        if not player or not player.has_permission("easychest.command.use"):
            return

        block = event.block
        if not block or block.type != "minecraft:chest":
            return

        world_name = self.get_world_name(block)
        x, y, z = block.x, block.y, block.z

        chest_data = self.db_manager.get_chest(x, y, z, world_name)
        if chest_data is None:
            x2, y2, z2 = self.get_double_chest_pos(block, x, y, z, world_name)
            if x2 is not None:
                chest_data = self.db_manager.get_chest(x2, y2, z2, world_name)

        if chest_data is None:
            return

        if player.name == chest_data.owner or player.has_permission("easychest.admin"):
            player.send_message("§c请先解锁箱子再破坏!")
            event.is_cancelled = True
            return

        player.send_message(f"§c这个箱子已经被 §e{chest_data.owner} §c上锁了!")
        event.is_cancelled = True

    @event_handler
    def on_block_place(self, event: BlockPlaceEvent):
        player = event.player
        
        block_placed_state = getattr(event, 'block_placed_state', None)
        if block_placed_state:
            if block_placed_state.type != "minecraft:chest":
                return
            x, y, z = block_placed_state.x, block_placed_state.y, block_placed_state.z
        else:
            if event.block and event.block.type == "minecraft:chest":
                x, y, z = event.block.x, event.block.y, event.block.z
            else:
                block_against = getattr(event, 'block_against', None)
                if not block_against:
                    return
                bx, by, bz = block_against.x, block_against.y, block_against.z
                player_loc = player.location
                px, py, pz = player_loc.x, player_loc.y, player_loc.z
                
                dx = px - bx
                dz = pz - bz
                
                if abs(dx) > abs(dz):
                    x, y, z = bx + (1 if dx > 0 else -1), by, bz
                else:
                    x, y, z = bx, by, bz + (1 if dz > 0 else -1)
        
        world_name = self.get_world_name(player)
        
        chest_data = self.db_manager.get_chest(x, y, z, world_name)
        if chest_data:
            return

        for ax, ay, az in self.iter_adjacent_positions(x, y, z):
            adj_data = self.db_manager.get_chest(ax, ay, az, world_name)
            if adj_data:
                is_single = (adj_data.x == adj_data.x2 and adj_data.y == adj_data.y2 and adj_data.z == adj_data.z2)
                if is_single:
                    adj_data.x2 = x
                    adj_data.y2 = y
                    adj_data.z2 = z
                    self.db_manager._rebuild_index()
                    self.db_manager._save_data()
                    break

    def get_chest_under_player(self, player):
        world_name = self.get_world_name(player)
        x = math.floor(player.location.x)
        y = math.floor(player.location.y)
        z = math.floor(player.location.z)
        
        block = player.location.dimension.get_block_at(x, y, z)
        
        if block and block.type == "minecraft:chest":
            chest_data = self.db_manager.get_chest(x, y, z, world_name)
            if chest_data:
                return chest_data
            
            for ax, ay, az in self.iter_adjacent_positions(x, y, z):
                adj_block = player.location.dimension.get_block_at(ax, ay, az)
                if adj_block and adj_block.type == "minecraft:chest":
                    chest_data = self.db_manager.get_chest(ax, ay, az, world_name)
                    if chest_data:
                        return chest_data
        
        return None
    
    def get_chest_block_under_player(self, player):
        x = math.floor(player.location.x)
        y = math.floor(player.location.y)
        z = math.floor(player.location.z)
        
        block = player.location.dimension.get_block_at(x, y, z)
        
        if block and block.type == "minecraft:chest":
            return (x, y, z, block)
        return None

    def show_shop_help(self, sender):
        sender.send_message("§6=== 商店箱子帮助 ===")
        sender.send_message("§7/ec shop §f- 将脚下箱子设为商店")
        sender.send_message("§7/ec shop add <价格> §f- 上传手中物品到商店")
        sender.send_message("§7/ec shop remove <商品ID> §f- 移除商品")
        sender.send_message("§7/ec shop price <商品ID> <新价格> §f- 修改价格")
        sender.send_message("§7/ec shop infinite §f- 设置无限库存(OP)")
        sender.send_message("§7站在商店箱子上点击即可购买")

    def show_recycle_help(self, sender):
        sender.send_message("§6=== 回收箱子帮助 ===")
        sender.send_message("§7/ec recycle §f- 将脚下箱子设为回收箱")
        sender.send_message("§7/ec recycle request <价格> §f- 申请回收手中物品")
        sender.send_message("§7/ec recycle accept <委托ID> §f- 接受委托")
        sender.send_message("§7/ec recycle reject <委托ID> §f- 拒绝委托")
        sender.send_message("§7/ec recycle list §f- 查看待处理委托")

    def show_chest_menu(self, sender):
        form = ActionForm()
        form.title = "§6§l箱子菜单"
        form.content = "§7欢迎使用箱子管理系统\n\n"
        form.add_button("§a查看我的商店")
        form.add_button("§e查看我的回收箱")
        form.add_button("§b附近的商店")
        form.add_button("§c插件帮助")
        form.add_button("关闭")

        def on_submit(player, idx):
            if idx is None:
                return
            if idx == 0:
                self._show_my_shops(player)
            elif idx == 1:
                self._show_my_recycles(player)
            elif idx == 2:
                self._show_nearby_shops(player)
            elif idx == 3:
                self.show_help(player)
            elif idx == 4:
                pass

        form.on_submit = on_submit
        sender.send_form(form)

    def _show_my_shops(self, player):
        shops = [c for c in self.db_manager.get_player_chests(player.name) if c.is_shop]
        if not shops:
            player.send_message("§7你还没有设置任何商店")
            return
        
        form = ActionForm()
        form.title = "§6§l我的商店"
        form.content = f"§7你有 §e{len(shops)} §7个商店\n\n"
        
        for shop in shops:
            form.add_button(f"§a商店 @ ({shop.x}, {shop.y}, {shop.z})")
        
        def on_submit(player, idx):
            if idx is None or idx >= len(shops):
                return
            self._show_shop_items(player, shops[idx])

        form.on_submit = on_submit
        player.send_form(form)

    def _show_my_recycles(self, player):
        recycles = [c for c in self.db_manager.get_player_chests(player.name) if c.is_recycle]
        if not recycles:
            player.send_message("§7你还没有设置任何回收箱")
            return
        
        player.send_message(f"§7你有 §e{len(recycles)} §7个回收箱")
        for r in recycles:
            pending = len([l for l in r.recycle_listings if l.status == "pending"])
            player.send_message(f"§7- 回收箱 @ ({r.x}, {r.y}, {r.z}) §e{pending}§7个待处理委托")

    def _show_nearby_shops(self, player):
        shops = self.db_manager.get_shop_chests()
        if not shops:
            player.send_message("§7附近没有商店")
            return
        
        form = ActionForm()
        form.title = "§6§l附近商店"
        form.content = f"§7附近有 §e{len(shops)} §7个商店\n\n"
        
        for shop in shops[:10]:
            form.add_button(f"§a{shop.owner}的商店")

        def on_submit(player, idx):
            if idx is None or idx >= len(shops):
                return
            self._show_shop_items(player, shops[idx])

        form.on_submit = on_submit
        player.send_form(form)

    def _show_shop_items(self, player, chest):
        is_owner = player.name == chest.owner or player.has_permission("easychest.admin")
        
        form = ActionForm()
        form.title = f"§6§l{chest.owner}的商店"
        form.content = f"§7店主: §e{chest.owner}\n"
        form.content += f"§7你的金币: §e{self.economy_manager.get_money(player.name)}\n\n"
        
        if not chest.shop_items:
            form.content += "§7这个商店还没有商品\n\n"
        else:
            form.content += f"§7商品列表:\n"
        
        for item in chest.shop_items[:10]:
            stock = "§a∞" if chest.infinite_stock or item.is_infinite else f"§e{item.amount}个"
            plugin_print(f"获取物品图标: {item.item_name}", "DEBUG")
            form.add_button(
                f"§b{item.item_name}\n§7数量: {item.amount}\n§6价格: {item.price}金币\n§7库存: {stock}",
                icon=f"textures/items/{item.item_name}"
            )

        if is_owner:
            form.add_button("§6商店管理")
        
        form.add_button("关闭")

        def on_submit(player, idx):
            if idx is None:
                return
            
            item_count = len(chest.shop_items[:10])
            
            if idx < item_count:
                item = chest.shop_items[idx]
                self._confirm_buy(player, chest, item)
            elif is_owner:
                if item_count > 0 and idx == item_count:
                    self._show_shop_management(player, chest)
                elif item_count == 0 and idx == 0:
                    self._show_shop_management(player, chest)
                elif idx == item_count + 1 or (item_count == 0 and idx == 1):
                    pass

        form.on_submit = on_submit
        player.send_form(form)

    def _show_shop_management(self, player, chest):
        is_owner = player.name == chest.owner or player.has_permission("easychest.admin")
        
        form = ActionForm()
        form.title = "§6§l商店管理"
        form.content = f"§7店主: §e{chest.owner}\n"
        form.content += f"§7商品数量: §e{len(chest.shop_items)}\n"
        form.content += f"§7无限库存: §e{'是' if chest.infinite_stock else '否'}\n\n"
        
        if chest.shop_items:
            form.content += "§7商品列表:\n"
            for item in chest.shop_items[:10]:
                form.add_button(f"§c移除 {item.item_name} x{item.amount}", icon=self.get_item_icon(item.item_name))
        
        form.add_button("§e添加商品")
        form.add_button("§b设置无限库存" if not chest.infinite_stock else "§7取消无限库存")
        form.add_button("§c取消商店")
        form.add_button("返回")
        
        def on_submit(player, idx):
            if idx is None:
                return
            
            item_count = len(chest.shop_items[:10])
            
            if chest.shop_items and idx < item_count:
                item = chest.shop_items[idx]
                if self.db_manager.remove_shop_item(chest.chest_id, item.item_id):
                    returned_item = self.create_item_stack(item.item_type, item.amount, item.nbt_data)
                    if returned_item:
                        player.inventory.add_item(returned_item)
                        player.send_message(f"§a已移除商品并返还: §e{item.item_name} x{item.amount}")
                    self._show_shop_management(player, chest)
                else:
                    player.send_message("§c移除失败!")
            elif chest.shop_items:
                if idx == item_count:
                    self._prompt_add_shop_item(player, chest)
                elif idx == item_count + 1:
                    new_state = not chest.infinite_stock
                    if self.db_manager.set_infinite_stock(chest.chest_id, new_state):
                        chest.infinite_stock = new_state
                        player.send_message(f"§a无限库存已§e{'开启' if new_state else '关闭'}")
                    self._show_shop_management(player, chest)
                elif idx == item_count + 2:
                    self._cancel_shop(player, chest)
                elif idx == item_count + 3:
                    self._show_shop_items(player, chest)
            else:
                if idx == 0:
                    self._prompt_add_shop_item(player, chest)
                elif idx == 1:
                    new_state = not chest.infinite_stock
                    if self.db_manager.set_infinite_stock(chest.chest_id, new_state):
                        chest.infinite_stock = new_state
                        player.send_message(f"§a无限库存已§e{'开启' if new_state else '关闭'}")
                    self._show_shop_management(player, chest)
                elif idx == 2:
                    self._cancel_shop(player, chest)
                elif idx == 3:
                    self._show_shop_items(player, chest)
        
        form.on_submit = on_submit
        player.send_form(form)

    def _prompt_add_shop_item(self, player, chest):
        item = player.inventory.item_in_main_hand
        if not item or item.type.id == "minecraft:air":
            player.send_message("§c你手里没有物品!")
            return
        
        from endstone.form import ModalForm, Label, TextInput
        
        form = ModalForm()
        form.title = "§6§l设置商品价格"
        form.add_control(Label("§7物品: §e" + item.type.id.replace("minecraft:", "")))
        form.add_control(TextInput("§7请输入售价(金币):", ""))
        
        def on_submit(player, responses):
            if responses is None:
                return
            try:
                if isinstance(responses, str):
                    responses = json.loads(responses)
                price_text = responses[1] if len(responses) > 1 else ""
                if not price_text or str(price_text).strip() in ('', 'null'):
                    player.send_message("§c请输入价格!")
                    return
                price = int(str(price_text).strip())
                if price <= 0:
                    player.send_message("§c价格必须大于0!")
                    return
                
                # 获取NBT数据
                nbt_data = None
                try:
                    if item.nbt:
                        nbt_data = item.nbt.to_dict() if hasattr(item.nbt, 'to_dict') else str(item.nbt)
                except:
                    pass
                
                shop_item = ShopItem(
                    item_id=str(uuid.uuid4()),
                    item_type=item.type.id,
                    item_name=item.type.id.replace("minecraft:", ""),
                    amount=item.amount,
                    price=price,
                    nbt_data=nbt_data
                )
                
                if self.db_manager.add_shop_item(chest.chest_id, shop_item):
                    # 从玩家背包扣除物品
                    player.inventory.item_in_main_hand = None
                    player.send_message(f"§a已添加商品: §e{item.type.id.replace('minecraft:', '')} x{item.amount} §a价格: §6{price}金币")
                else:
                    player.send_message("§c添加失败!")
            except ValueError:
                player.send_message(f"§c请输入有效的数字!")
        
        form.on_submit = on_submit
        player.send_form(form)

    def _cancel_shop(self, player, chest):
        returned_items = []
        for shop_item in chest.shop_items:
            item = self.create_item_stack(shop_item.item_type, shop_item.amount, shop_item.nbt_data)
            if item:
                player.inventory.add_item(item)
                returned_items.append(f"{shop_item.item_name} x{shop_item.amount}")
        
        if self.db_manager.set_shop_mode(chest.chest_id, False):
            chest.is_shop = False
            chest.shop_items = []
            self.db_manager._save_data()
            
            if returned_items:
                player.send_message(f"§a商店已取消! 物品已返还:")
                for item_str in returned_items:
                    player.send_message(f"§7- {item_str}")
            else:
                player.send_message("§a商店已取消!")
        else:
            player.send_message("§c取消商店失败!")

    def _show_recycle_menu(self, player, chest):
        is_owner = player.name == chest.owner or player.has_permission("easychest.admin")
        
        form = ActionForm()
        form.title = f"§6§l{chest.owner}的回收箱"
        form.content = f"§7位置: §f({chest.x}, {chest.y}, {chest.z})\n\n"
        
        if is_owner:
            pending = [l for l in chest.recycle_listings if l.status == "pending"]
            if pending:
                form.content += f"§7待处理委托: §e{len(pending)}\n\n"
                for listing in pending[:5]:
                    form.add_button(f"§e{listing.item_name} x{listing.amount} §7- §6{listing.price}金币\n§7申请人: {listing.requester}")
            else:
                form.content += "§7没有待处理委托\n\n"
            form.add_button("§7发布回收委托")
            form.add_button("关闭")
        else:
            form.content += "§7手里拿着物品可以发布回收委托\n\n"
            form.add_button("§7发布回收委托")
            form.add_button("关闭")
        
        def on_submit(player, idx):
            if idx is None:
                return
            pending = [l for l in chest.recycle_listings if l.status == "pending"]
            pending_count = len(pending)
            
            if is_owner:
                if pending and idx < pending_count:
                    self._show_listing_action_menu(player, chest, pending[idx])
                elif idx == pending_count:
                    self._prompt_recycle_request(player, chest)
                elif idx == pending_count + 1:
                    pass
            else:
                if idx == 0:
                    self._prompt_recycle_request(player, chest)
                elif idx == 1:
                    pass
            
        form.on_submit = on_submit
        player.send_form(form)

    def _show_listing_action_menu(self, player, chest, listing):
        form = ActionForm()
        form.title = "§6§l委托详情"
        form.content = f"§7物品: §e{listing.item_name} x{listing.amount}\n"
        form.content += f"§7价格: §6{listing.price} 金币\n"
        form.content += f"§7申请人: §f{listing.requester}\n\n"
        
        form.add_button("§a接受委托")
        form.add_button("§c拒绝委托")
        form.add_button("返回")
        
        def on_submit(player, idx):
            if idx is None:
                return
            if idx == 0:
                self._accept_recycle_listing(player, chest, listing)
            elif idx == 1:
                self._reject_recycle_listing(player, chest, listing)
            elif idx == 2:
                self._show_recycle_menu(player, chest)
        
        form.on_submit = on_submit
        player.send_form(form)

    def _accept_recycle_listing(self, player, chest, listing):
        if not self.economy_manager.has_money(player.name, listing.price):
            player.send_message(f"§c你的金币不足! 需要 {listing.price} 金币")
            return
        
        if not self.economy_manager.remove_money(player.name, listing.price):
            player.send_message("§c扣款失败!")
            return
        
        buyback_item = self.create_item_stack(listing.item_type, listing.amount)
        if not buyback_item:
            player.send_message("§c物品数据错误!")
            self.economy_manager.add_money(player.name, listing.price)
            return
        
        requester_online = self.server.get_player(listing.requester)
        if requester_online:
            remaining = requester_online.inventory.add_item(buyback_item)
            requester_online.send_message(f"§a你的 §e{listing.item_name} x{listing.amount} §a已被回收!")
            requester_online.send_message(f"§7获得: §6{listing.price} 金币")
        else:
            self.economy_manager.add_money(listing.requester, listing.price)
        
        self.db_manager.update_recycle_status(chest.chest_id, listing.listing_id, "completed")
        player.send_message(f"§a成功回收 §e{listing.item_name} x{listing.amount}")
        player.send_message(f"§7已支付: §6{listing.price} 金币 §7给 {listing.requester}")

    def _reject_recycle_listing(self, player, chest, listing):
        self.db_manager.update_recycle_status(chest.chest_id, listing.listing_id, "rejected")
        player.send_message(f"§a已拒绝回收委托: §e{listing.item_name} x{listing.amount}")
        
        requester_online = self.server.get_player(listing.requester)
        if requester_online:
            requester_online.send_message(f"§c你的 §e{listing.item_name} x{listing.amount} §c回收委托已被拒绝")

    def _prompt_recycle_request(self, player, chest):
        item = player.inventory.item_in_main_hand
        if not item or item.type.id == "minecraft:air":
            player.send_message("§c你手里没有物品!")
            return
        
        from endstone.form import ModalForm, Label, TextInput
        
        form = ModalForm()
        form.title = "§6§l发布回收委托"
        form.add_control(Label(f"§7物品: §e{item.type.id.replace('minecraft:', '')} x{item.amount}"))
        form.add_control(TextInput("§7请输入期望价格(金币):", ""))
        
        def on_submit(player, responses):
            if responses is None:
                return
            try:
                if isinstance(responses, str):
                    responses = json.loads(responses)
                price_text = responses[1] if len(responses) > 1 else ""
                if not price_text or str(price_text).strip() in ('', 'null'):
                    player.send_message("§c请输入价格!")
                    return
                price = int(str(price_text).strip())
                if price <= 0:
                    player.send_message("§c价格必须大于0!")
                    return
                
                listing = RecycleListing(
                    listing_id=str(uuid.uuid4()),
                    item_type=item.type.id,
                    item_name=item.type.id.replace("minecraft:", ""),
                    amount=item.amount,
                    requester=player.name,
                    price=price,
                    status="pending",
                    created_time=time.time()
                )
                
                if self.db_manager.add_recycle_listing(chest.chest_id, listing):
                    player.send_message(f"§a回收委托发布成功!")
                    player.send_message(f"§7物品: §e{item.type.id.replace('minecraft:', '')} x{item.amount}")
                    player.send_message(f"§7价格: §6{price} 金币")
                    player.send_message(f"§7等待回收箱主人确认...")
                else:
                    player.send_message("§c发布失败,可能回收箱委托已满!")
            except ValueError:
                player.send_message(f"§c请输入有效的数字!")
        
        form.on_submit = on_submit
        player.send_form(form)

    def _confirm_buy(self, player, chest, item):
        if not self.economy_manager.has_money(player.name, item.price):
            player.send_message("§c你的金币不足!")
            return
        
        if not chest.infinite_stock and not item.is_infinite and item.amount <= 0:
            player.send_message("§c该商品已售罄!")
            return
        
        from endstone.form import ModalForm, Label

        bought_item = self.create_item_stack(item.item_type, item.amount, item.nbt_data)
        if not bought_item:
            player.send_message("§c商品数据错误!")
            return

        form = ModalForm()
        form.title = "§6§l确认购买"
        form.add_control(Label(f"§7物品: §e{item.item_name} x{item.amount}\n§7价格: §6{item.price} 金币\n\n§7如果背包空间不足,物品将被丢到地上"))
        
        def on_submit(player, responses):
            if responses is None:
                return
            
            # 非无限库存时，检查并从卖家背包扣除物品
            if not chest.infinite_stock and not item.is_infinite:
                seller = self.server.get_player(chest.owner)
                if seller:
                    # 尝试从卖家背包扣除物品
                    remove_item = self.create_item_stack(item.item_type, item.amount)
                    if not remove_item:
                        player.send_message("§c商品数据错误!")
                        return
                    removed = seller.inventory.remove_item(remove_item)
                    if removed < item.amount:
                        player.send_message("§c卖家库存不足,购买失败!")
                        return
                else:
                    # 卖家不在线，检查数据库库存
                    if item.amount <= 0:
                        player.send_message("§c该商品已售罄!")
                        return
            
            if not self.economy_manager.remove_money(player.name, item.price):
                player.send_message("§c金币不足,购买失败!")
                return
            
            self.economy_manager.add_money(chest.owner, item.price)

            remaining = player.inventory.add_item(bought_item)
            if remaining:
                player.location.dimension.drop_item(player.location, bought_item)
                player.send_message("§e背包空间不足,物品已丢到脚下!")
            
            self.db_manager.decrease_shop_item_stock(chest.chest_id, item.item_id)
            player.send_message(f"§a购买成功! §7- §e{item.item_name} x{item.amount}")
            player.send_message(f"§7花费: §6{item.price} 金币")

        form.on_submit = on_submit
        player.send_form(form)

    def show_help(self, sender):
        sender.send_message("§6=== EasyChest 帮助 ===")
        sender.send_message("§7/ec lock §f- 锁定箱子")
        sender.send_message("§7/ec unlock §f- 解锁箱子")
        sender.send_message("§7/ec shop §f- 设置商店箱子")
        sender.send_message("§7/ec recycle §f- 设置回收箱子")
        sender.send_message("§7/ec list §f- 查看我的箱子")
        sender.send_message("§7/ec share <玩家> §f- 共享箱子")
        sender.send_message("§7/ec menu §f- 打开箱子菜单")
        sender.send_message("§7/ec reload §f- 重载配置")
        sender.send_message("")
        sender.send_message("§6=== 交互方式 ===")
        sender.send_message("§7右键箱子 §f- 打开菜单/商店/回收箱")
        sender.send_message("§7蹲下+左键+木棍 §f- 打开管理菜单")

    def on_command(self, sender, command, args):
        if command.name == "easychest":
            if len(args) > 0 and args[0] == "reload":
                if sender.has_permission("easychest.admin"):
                    self.load_config()
                    if self.db_manager:
                        self.db_manager._load_data()
                    sender.send_message("§a配置已重新加载!")
                else:
                    sender.send_message("§c你没有管理员权限!")
                return True
            
            if len(args) > 0 and args[0] == "list":
                player_chests = self.db_manager.get_player_chests(sender.name)
                if not player_chests:
                    sender.send_message("§7你还没有锁定任何箱子")
                    return True
                sender.send_message(f"§6=== 你锁定的箱子 ({len(player_chests)}) ===")
                for chest in player_chests:
                    is_double = not (chest.x == chest.x2 and chest.y == chest.y2 and chest.z == chest.z2)
                    chest_type = "大箱子" if is_double else "箱子"
                    shared = f" §7[共享: {', '.join(chest.shared_with)}]" if chest.shared_with else ""
                    sender.send_message(f"§e{chest.chest_id[:8]}... §7- {chest_type} §fat ({chest.x}, {chest.y}, {chest.z}){shared}")
                return True
            
            if len(args) > 0 and args[0] == "lock":
                chest_block = self.get_chest_block_under_player(sender)
                if not chest_block:
                    sender.send_message("§c你脚下没有箱子!")
                    return True
                x, y, z, block = chest_block
                chest_data = self.get_chest_under_player(sender)
                if chest_data:
                    sender.send_message("§c这个箱子已经被锁定了!")
                    return True
                max_chests = self.plugin_config.get("maxChestsPerPlayer", 10)
                player_chests = self.db_manager.get_player_chests(sender.name)
                if len(player_chests) >= max_chests:
                    sender.send_message(f"§c你最多只能锁定 {max_chests} 个箱子!")
                    return True
                world_name = self.get_world_name(sender)
                
                plugin_print(f"[DEBUG] 锁定箱子: 玩家在 ({x}, {y}, {z}), 方块类型={block.type}", "DEBUG")
                
                x2, y2, z2 = None, None, None
                for ax, ay, az in self.iter_adjacent_positions(x, y, z):
                    adj_block = sender.location.dimension.get_block_at(ax, ay, az)
                    if adj_block and adj_block.type == "minecraft:chest":
                        x2, y2, z2 = ax, ay, az
                        plugin_print(f"[DEBUG] 发现相邻箱子在 ({ax}, {ay}, {az})", "DEBUG")
                        break
                
                if x2 is not None:
                    chest_id = str(uuid.uuid4())
                    chest = LockedChest(
                        chest_id=chest_id,
                        owner=sender.name,
                        x=x, y=y, z=z,
                        x2=x2, y2=y2, z2=z2,
                        world=world_name,
                        created_time=time.time(),
                        shared_with=[]
                    )
                    if self.db_manager.lock_chest(chest):
                        sender.send_message("§a大箱子锁定成功!")
                    else:
                        sender.send_message("§c锁定箱子失败!")
                else:
                    chest_id = str(uuid.uuid4())
                    chest = LockedChest(
                        chest_id=chest_id,
                        owner=sender.name,
                        x=x, y=y, z=z,
                        x2=x, y2=y, z2=z,
                        world=world_name,
                        created_time=time.time(),
                        shared_with=[]
                    )
                    if self.db_manager.lock_chest(chest):
                        sender.send_message(f"§a箱子锁定成功! 位置: {x}, {y}, {z}")
                    else:
                        sender.send_message("§c锁定箱子失败!")
                return True
            
            if len(args) > 0 and args[0] == "unlock":
                chest_data = self.get_chest_under_player(sender)
                if not chest_data:
                    sender.send_message("§c你脚下没有箱子或箱子未上锁!")
                    return True
                if chest_data.owner != sender.name and not sender.has_permission("easychest.admin"):
                    sender.send_message("§c你只能解锁自己的箱子!")
                    return True
                if self.db_manager.unlock_chest(chest_data.chest_id):
                    sender.send_message("§a箱子解锁成功!")
                else:
                    sender.send_message("§c解锁箱子失败!")
                return True
            
            if len(args) > 0 and args[0] == "share":
                target_player = args[1] if len(args) > 1 else None
                if not target_player:
                    sender.send_message("§c请输入: /easychest share <player>")
                    sender.send_message("§7请站在要共享的箱子上使用此命令")
                    return True
                chest_data = self.get_chest_under_player(sender)
                if not chest_data:
                    sender.send_message("§c你脚下没有箱子或箱子未上锁!")
                    return True
                if chest_data.owner != sender.name and not sender.has_permission("easychest.admin"):
                    sender.send_message("§c你只能管理自己的箱子!")
                    return True
                if target_player == sender.name:
                    sender.send_message("§c你不能将自己设为共享玩家!")
                    return True
                if target_player in chest_data.shared_with:
                    sender.send_message(f"§e{target_player} §c已经在共享列表中了!")
                    return True
                if self.db_manager.share_chest(chest_data.chest_id, target_player):
                    sender.send_message(f"§a已添加 §e{target_player} §a为共享玩家!")
                else:
                    sender.send_message("§c添加共享玩家失败!")
                return True
            
            if len(args) > 0 and args[0] == "unshare":
                target_player = args[1] if len(args) > 1 else None
                if not target_player:
                    sender.send_message("§c请输入: /easychest unshare <player>")
                    sender.send_message("§7请站在要取消共享的箱子上使用此命令")
                    return True
                chest_data = self.get_chest_under_player(sender)
                if not chest_data:
                    sender.send_message("§c你脚下没有箱子或箱子未上锁!")
                    return True
                if chest_data.owner != sender.name and not sender.has_permission("easychest.admin"):
                    sender.send_message("§c你只能管理自己的箱子!")
                    return True
                if target_player not in chest_data.shared_with:
                    sender.send_message(f"§e{target_player} §c不在共享列表中!")
                    return True
                if self.db_manager.unshare_chest(chest_data.chest_id, target_player):
                    sender.send_message(f"§a已移除 §e{target_player} §a的共享权限!")
                else:
                    sender.send_message("§c移除共享失败!")
                return True
            
            if len(args) > 0 and args[0] == "shop":
                chest_block = self.get_chest_block_under_player(sender)
                if not chest_block:
                    sender.send_message("§c你脚下没有箱子!")
                    return True
                x, y, z, block = chest_block
                world_name = self.get_world_name(sender)
                
                x2, y2, z2 = None, None, None
                for ax, ay, az in self.iter_adjacent_positions(x, y, z):
                    adj_block = sender.location.dimension.get_block_at(ax, ay, az)
                    if adj_block and adj_block.type == "minecraft:chest":
                        x2, y2, z2 = ax, ay, az
                        break
                
                chest_data = self.get_chest_under_player(sender)
                if chest_data:
                    if chest_data.is_recycle:
                        sender.send_message("§c这个箱子已经是回收箱子了!")
                        return True
                    if chest_data.is_shop:
                        sender.send_message("§a这个箱子已经是商店了!")
                        return True
                    if chest_data.owner != sender.name and not sender.has_permission("easychest.admin"):
                        sender.send_message("§c你只能管理自己的箱子!")
                        return True
                else:
                    if sender.has_permission("easychest.admin"):
                        sender.send_message("§c该箱子未被锁定，需要OP权限才能设置未锁定的箱子为商店!")
                        return True
                    chest_id = str(uuid.uuid4())
                    chest = LockedChest(
                        chest_id=chest_id,
                        owner=sender.name,
                        x=x, y=y, z=z,
                        x2=x2 if x2 else x,
                        y2=y2 if y2 else y,
                        z2=z2 if z2 else z,
                        world=world_name,
                        created_time=time.time(),
                        shared_with=[],
                        is_shop=True
                    )
                    if self.db_manager.lock_chest(chest):
                        sender.send_message("§a已将该箱子设置为商店并锁定!")
                    else:
                        sender.send_message("§c设置商店失败!")
                    return True
                
                if self.db_manager.set_shop_mode(chest_data.chest_id, True):
                    sender.send_message("§a已将该箱子设置为商店!")
                else:
                    sender.send_message("§c设置商店失败!")
                return True
            
            if len(args) > 0 and args[0] == "recycle":
                chest_block = self.get_chest_block_under_player(sender)
                if not chest_block:
                    sender.send_message("§c你脚下没有箱子!")
                    return True
                x, y, z, block = chest_block
                world_name = self.get_world_name(sender)
                
                x2, y2, z2 = None, None, None
                for ax, ay, az in self.iter_adjacent_positions(x, y, z):
                    adj_block = sender.location.dimension.get_block_at(ax, ay, az)
                    if adj_block and adj_block.type == "minecraft:chest":
                        x2, y2, z2 = ax, ay, az
                        break
                
                chest_data = self.get_chest_under_player(sender)
                if chest_data:
                    if chest_data.is_shop:
                        sender.send_message("§c这个箱子已经是商店了!")
                        return True
                    if chest_data.is_recycle:
                        sender.send_message("§a这个箱子已经是回收箱子了!")
                        return True
                    if chest_data.owner != sender.name and not sender.has_permission("easychest.admin"):
                        sender.send_message("§c你只能管理自己的箱子!")
                        return True
                else:
                    if sender.has_permission("easychest.admin"):
                        sender.send_message("§c该箱子未被锁定,需要OP权限才能设置未锁定的箱子为回收箱!")
                        return True
                    chest_id = str(uuid.uuid4())
                    chest = LockedChest(
                        chest_id=chest_id,
                        owner=sender.name,
                        x=x, y=y, z=z,
                        x2=x2 if x2 else x,
                        y2=y2 if y2 else y,
                        z2=z2 if z2 else z,
                        world=world_name,
                        created_time=time.time(),
                        shared_with=[],
                        is_recycle=True
                    )
                    if self.db_manager.lock_chest(chest):
                        sender.send_message("§a已将该箱子设置为回收箱并锁定!")
                    else:
                        sender.send_message("§c设置回收箱失败!")
                    return True
                
                if self.db_manager.set_recycle_mode(chest_data.chest_id, True):
                    sender.send_message("§a已将该箱子设置为回收箱子!")
                else:
                    sender.send_message("§c设置回收箱子失败!")
                return True
            
            sender.send_message("§6=== EasyChest ===")
            sender.send_message("§7/easychest lock §f- 锁定箱子(需站在箱子上)")
            sender.send_message("§7/easychest unlock §f- 解锁箱子(需站在箱子上)")
            sender.send_message("§7/easychest shop §f- 设置商店(需站在箱子上)")
            sender.send_message("§7/easychest recycle §f- 设置回收(需站在箱子上)")
            sender.send_message("§7/easychest list §f- 查看我的箱子")
            sender.send_message("§7/easychest share <玩家> §f- 共享箱子")
            sender.send_message("§7/easychest menu §f- 打开箱子菜单")
            sender.send_message("§7/easychest reload §f- 重载配置")
            return True
        
        if command.name == "easychest":
            if len(args) > 0 and args[0] == "menu":
                self.show_chest_menu(sender)
                return True
        
        return False

    @event_handler
    def on_player_join(self, event: PlayerJoinEvent):
        player = event.player
        player.send_message(f"§6欢迎使用 {plugin_name}!")
        player.send_message(f"§7右键箱子 §f- 打开菜单")
        player.send_message(f"§7蹲下+左键+木棍 §f- 打开管理菜单")
