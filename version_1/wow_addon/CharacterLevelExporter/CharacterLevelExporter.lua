-- Character Level Exporter for WoW Classic
-- Tracks up to 3 characters and exports their levels to a JSON file

local addonName = "CharacterLevelExporter"
local db

-- Default saved variables structure
local defaults = {
    characters = {},
    exportPath = nil, -- Will be set to WTF/Account/[Account]/SavedVariables/CharacterLevelExporter.lua directory
}

-- Initialize addon
local frame = CreateFrame("Frame")
frame:RegisterEvent("ADDON_LOADED")
frame:RegisterEvent("PLAYER_LOGIN")
frame:RegisterEvent("PLAYER_LEVEL_UP")

-- Get the export directory (same directory as SavedVariables)
local function getExportDirectory()
    -- Users configure this via slash command
    if db.exportPath then
        return db.exportPath
    end
    return nil -- Will prompt user to set path
end

-- Normalize path separators based on OS
local function normalizePath(path)
    if not path then return nil end
    -- Detect OS by checking if path contains backslashes (Windows) or forward slashes (Unix)
    -- WoW on Windows uses backslashes, on Linux/Mac uses forward slashes
    -- We'll preserve the user's input but ensure consistency
    return path
end

-- Export character data to JSON file
local function exportToJSON()
    if not db.characters or #db.characters == 0 then
        print("|cff00ff00[CharacterLevelExporter]|r No character data to export.")
        return
    end
    
    local exportDir = getExportDirectory()
    if not exportDir then
        print("|cffff0000[CharacterLevelExporter]|r Export path not set! Use /cle setpath <path>")
        print("|cffffffffExample:|r /cle setpath C:\\Users\\YourName\\epaper_dashboard")
        return
    end
    
    -- Build JSON string
    local jsonLines = {"{"}
    table.insert(jsonLines, '  "wow_characters": [')
    
    -- Escape JSON special characters
    local function escapeJson(str)
        if not str then return "" end
        str = tostring(str)
        str = str:gsub("\\", "\\\\")  -- Backslash
        str = str:gsub('"', '\\"')    -- Quote
        str = str:gsub("\n", "\\n")   -- Newline
        str = str:gsub("\r", "\\r")   -- Carriage return
        str = str:gsub("\t", "\\t")   -- Tab
        return str
    end
    
    local charEntries = {}
    for i, char in ipairs(db.characters) do
        if i <= 3 then -- Only export first 3 characters
            local name = escapeJson(char.name)
            local level = escapeJson(tostring(char.level))
            table.insert(charEntries, string.format('    {"name": "%s", "level": "%s"}', 
                name, level))
        end
    end
    
    -- If we have fewer than 3 characters, pad with placeholders
    while #charEntries < 3 do
        table.insert(charEntries, '    {"name": "Character ' .. (#charEntries + 1) .. '", "level": "---"}')
    end
    
    table.insert(jsonLines, table.concat(charEntries, ",\n"))
    table.insert(jsonLines, "  ]")
    table.insert(jsonLines, "}")
    
    local jsonContent = table.concat(jsonLines, "\n")
    
    -- Write to file (use forward slash for path separator - works on both Windows and Unix)
    -- If user provided Windows path with backslashes, we'll use it as-is
    local filePath = exportDir
    -- Ensure path ends with a separator
    if not (filePath:match("/$") or filePath:match("\\$")) then
        -- Check if path contains backslashes (Windows) or forward slashes (Unix)
        if filePath:match("\\") then
            filePath = filePath .. "\\wow_characters.json"
        else
            filePath = filePath .. "/wow_characters.json"
        end
    else
        filePath = filePath .. "wow_characters.json"
    end
    
    local file = io.open(filePath, "w")
    if file then
        file:write(jsonContent)
        file:close()
        print(string.format("|cff00ff00[CharacterLevelExporter]|r Exported %d character(s) to: %s", 
            math.min(#db.characters, 3), filePath))
    else
        print(string.format("|cffff0000[CharacterLevelExporter]|r Failed to write file: %s", filePath))
        print("|cffffffffMake sure the path exists and is writable.|r")
    end
end

-- Update or add character to the list
local function updateCharacter(name, level, realm)
    if not name or not level then
        return
    end
    
    -- Create full character identifier (name-realm)
    local charId = realm and (name .. "-" .. realm) or name
    
    -- Check if character already exists
    local found = false
    for i, char in ipairs(db.characters) do
        if char.id == charId then
            char.level = level
            char.lastSeen = time()
            found = true
            break
        end
    end
    
    -- Add new character if not found
    if not found then
        -- If we already have 3 characters, replace the oldest one
        if #db.characters >= 3 then
            table.sort(db.characters, function(a, b)
                return (a.lastSeen or 0) < (b.lastSeen or 0)
            end)
            db.characters[1] = {
                id = charId,
                name = name,
                level = level,
                realm = realm,
                lastSeen = time()
            }
        else
            table.insert(db.characters, {
                id = charId,
                name = name,
                level = level,
                realm = realm,
                lastSeen = time()
            })
        end
    end
    
    -- Auto-export on update
    exportToJSON()
end

-- Slash command handler
SLASH_CHARACTERLEVELEXPORTER1 = "/cle"
SLASH_CHARACTERLEVELEXPORTER2 = "/characterlevelexporter"
SlashCmdList["CHARACTERLEVELEXPORTER"] = function(msg)
    local command, arg = strsplit(" ", msg, 2)
    command = strlower(command or "")
    
    if command == "export" then
        exportToJSON()
    elseif command == "setpath" then
        if arg and arg ~= "" then
            -- Store path as provided (user knows their OS)
            db.exportPath = arg
            print(string.format("|cff00ff00[CharacterLevelExporter]|r Export path set to: %s", db.exportPath))
            exportToJSON()
        else
            print("|cffff0000[CharacterLevelExporter]|r Usage: /cle setpath <path>")
            print("|cffffffffWindows example:|r /cle setpath C:\\Users\\YourName\\epaper_dashboard")
            print("|cffffffffLinux/Mac example:|r /cle setpath /home/snailpo/epaper_dashboard")
        end
    elseif command == "list" then
        if #db.characters == 0 then
            print("|cffffffff[CharacterLevelExporter]|r No characters tracked yet.")
        else
            print("|cff00ff00[CharacterLevelExporter]|r Tracked characters:")
            for i, char in ipairs(db.characters) do
                print(string.format("  %d. %s (Level %s)", i, char.name, char.level))
            end
        end
    elseif command == "clear" then
        db.characters = {}
        print("|cff00ff00[CharacterLevelExporter]|r Character list cleared.")
    elseif command == "help" or command == "" then
        print("|cff00ff00[CharacterLevelExporter]|r Commands:")
        print("  |cffffffff/cle export|r - Export character data to JSON file")
        print("  |cffffffff/cle setpath <path>|r - Set export directory path")
        print("  |cffffffff/cle list|r - List tracked characters")
        print("  |cffffffff/cle clear|r - Clear character list")
        print("  |cffffffff/cle help|r - Show this help")
    else
        print("|cffff0000[CharacterLevelExporter]|r Unknown command. Use /cle help for help.")
    end
end

-- Event handler
frame:SetScript("OnEvent", function(self, event, ...)
    if event == "ADDON_LOADED" then
        local loadedAddonName = ...
        if loadedAddonName == addonName then
            -- Initialize saved variables
            if not CharacterLevelExporterDB then
                CharacterLevelExporterDB = {}
            end
            db = CharacterLevelExporterDB
            
            -- Apply defaults
            for k, v in pairs(defaults) do
                if db[k] == nil then
                    db[k] = v
                end
            end
            
            if not db.characters then
                db.characters = {}
            end
            
            print("|cff00ff00[CharacterLevelExporter]|r Loaded. Use /cle help for commands.")
            
            -- Try to set a default export path if not set
            if not db.exportPath then
                print("|cffffff00[CharacterLevelExporter]|r Export path not configured.")
                print("|cffffffffUse:|r /cle setpath <path>")
                print("|cffffffffWindows:|r /cle setpath C:\\Users\\YourName\\epaper_dashboard")
                print("|cffffffffLinux/Mac:|r /cle setpath /home/snailpo/epaper_dashboard")
            end
        end
    elseif event == "PLAYER_LOGIN" then
        -- Character has finished loading
        local name = UnitName("player")
        local level = UnitLevel("player")
        local realm = GetRealmName()
        
        if name and level then
            updateCharacter(name, level, realm)
            print(string.format("|cff00ff00[CharacterLevelExporter]|r Tracked: %s (Level %d)", name, level))
        end
    elseif event == "PLAYER_LEVEL_UP" then
        -- Character leveled up
        local name = UnitName("player")
        local level = UnitLevel("player")
        local realm = GetRealmName()
        
        if name and level then
            updateCharacter(name, level, realm)
            print(string.format("|cff00ff00[CharacterLevelExporter]|r Updated: %s (Level %d)", name, level))
        end
    end
end)

