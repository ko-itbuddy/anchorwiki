-- Roblox globals and services used by the source map and static map.
declare class Instance
    Name: string
    Parent: Instance?
    function FindFirstChild(self, name: string, recursive: boolean?): Instance?
    function WaitForChild(self, name: string, timeout: number?): Instance
end

declare class RBXScriptConnection
    function Disconnect(self): ()
end

declare class RBXScriptSignal
    function Connect(self, handler: (...any) -> ()): RBXScriptConnection
    function Wait(self): ...any
end

declare class DataModel extends Instance
    function GetService(self, name: string): Instance
end

declare class Folder extends Instance
end

declare class LuaSourceContainer extends Instance
end

declare class ModuleScript extends LuaSourceContainer
end

declare class Script extends LuaSourceContainer
end

declare class LocalScript extends LuaSourceContainer
end

declare class Player extends Instance
    UserId: number
end

declare class ReplicatedStorage extends Instance
end

declare class ServerScriptService extends Instance
end

declare class ServerStorage extends Instance
end

declare class StarterPlayer extends Instance
end

declare class StarterPlayerScripts extends Instance
end

declare class RemoteEvent extends Instance
    OnServerEvent: RBXScriptSignal
    OnClientEvent: RBXScriptSignal
    function FireServer(self, ...any): ()
    function FireClient(self, player: Player, ...any): ()
    function FireAllClients(self, ...any): ()
end

declare class RemoteFunction extends Instance
    OnServerInvoke: (Player, ...any) -> ...any
    OnClientInvoke: (...any) -> ...any
    function InvokeServer(self, ...any): ...any
    function InvokeClient(self, player: Player, ...any): ...any
end

declare class DataStore extends Instance
    function GetAsync(self, key: string): any
    function SetAsync(self, key: string, value: any): ()
end

declare class DataStoreService extends Instance
    function GetDataStore(self, name: string, scope: string?): DataStore
    function GetOrderedDataStore(self, name: string, scope: string?): DataStore
end

declare class MarketplaceService extends Instance
    ProcessReceipt: (any) -> any
    function UserOwnsGamePassAsync(self, userId: number, gamePassId: number): boolean
end

declare class CollectionService extends Instance
    function AddTag(self, instance: Instance, tag: string): ()
    function RemoveTag(self, instance: Instance, tag: string): ()
    function HasTag(self, instance: Instance, tag: string): boolean
    function GetTagged(self, tag: string): {Instance}
    function GetInstanceAddedSignal(self, tag: string): RBXScriptSignal
    function GetInstanceRemovedSignal(self, tag: string): RBXScriptSignal
end

declare game: DataModel
declare script: Instance
