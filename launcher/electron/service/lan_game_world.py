"""In-memory LAN game worlds and short-lived per-join access tokens."""
import secrets
import time


class GameWorld:
    def __init__(self, world_id, app_id, max_players):
        self.id = world_id
        self.app_id = app_id
        self.max_players = max_players
        self.created = time.monotonic()
        self.peers = {}
        self.tickets = {}

    def reserve(self):
        now = time.monotonic()
        self.tickets = {k: v for k, v in self.tickets.items() if now - v < 120}
        if len(self.peers) + len(self.tickets) >= self.max_players:
            return None
        token = secrets.token_hex(8)
        while token in self.tickets:
            token = secrets.token_hex(8)
        self.tickets[token] = now
        return token

    def attach(self, token, app_id, conn):
        now = time.monotonic()
        issued = self.tickets.get(token)
        if issued is None or now - issued >= 120 or app_id != self.app_id:
            return None
        slot = next((i for i in range(self.max_players) if i not in self.peers), None)
        if slot is None:
            return None
        del self.tickets[token]
        self.peers[slot] = conn
        return slot


class GameWorlds:
    def __init__(self):
        self.worlds = {}
        self.next_id = 42  # non-lobby world; no fixed or shared placeholder

    def create(self, app_id, min_players, max_players):
        if not app_id or not 1 <= min_players <= max_players <= 16:
            return None
        now = time.monotonic()
        for world_id, world in list(self.worlds.items()):
            if not world.peers and now - world.created >= 120:
                self.worlds.pop(world_id, None)
        if len(self.worlds) >= 64:
            return None
        world_id = self.next_id
        self.next_id += 1
        world = GameWorld(world_id, app_id, max_players)
        self.worlds[world_id] = world
        return world

    def get(self, world_id):
        return self.worlds.get(world_id)

    def remove_if_empty(self, world):
        if not world.peers:
            self.worlds.pop(world.id, None)
