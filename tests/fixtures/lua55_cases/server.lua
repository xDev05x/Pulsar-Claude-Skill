for i = 1, 10 do
  i = i + 1            -- HIT L001 line 2
end
for k, v in pairs({}) do
  v = tostring(v)      -- ok: not the control variable
  local t = { k = 1 }  -- ok: table field
  print(k)
end
for k, v in pairs({}) do
  k = tostring(k)      -- HIT L001 line 10
end
for i = 1, 3 do
  local i = i * 2      -- shadowed: skip
  i = i + 1
end
for i = 1, 3 do
  foo(i)
  i += 1               -- HIT L001 line 18
end
for _, x in ipairs({}) do
  local f = function(x) x = 2 end -- shadowed param: skip
end
for n = 1, 2 do
  self.n = 5           -- ok: field
  a, n = 1, 2          -- HIT L001 line 25
end
local global = true    -- HIT L002 line 27
print("global")        -- ok: string
