local Reading = {}

-- Measure with the same font and locale scale as the answer widgets. Break at
-- UTF-8 boundaries so that long Chinese paragraphs need no whitespace.
function Reading.Wrap(text, width, measure)
    local lines = {}
    text = (text or ""):gsub("\r\n", "\n"):gsub("\r", "\n")
    for paragraph in (text .. "\n"):gmatch("(.-)\n") do
        while measure(paragraph) > width do
            local low, high = 1, paragraph:utf8len()
            while low < high do
                local middle = math.floor((low + high + 1) / 2)
                if measure(paragraph:utf8sub(1, middle)) <= width then
                    low = middle
                else
                    high = middle - 1
                end
            end
            local line = paragraph:utf8sub(1, low)
            local space = line:match("^.*()[ \t]")
            if space and space > #line * .65 and paragraph:sub(#line + 1, #line + 1):match("[^ \t]") then
                line = line:sub(1, space)
            end
            lines[#lines + 1] = line:gsub("[ \t]+$", "")
            paragraph = paragraph:sub(#line + 1):gsub("^[ \t]+", "")
        end
        lines[#lines + 1] = paragraph
    end
    return lines
end

function Reading.Paginate(sections, width, rows, measure)
    local pages = {}
    for _, section in ipairs(sections) do
        local lines = Reading.Wrap(section.text, width, measure)
        for first = 1, #lines, rows do
            local page = {lines = {}, source = section.source, part = section.part}
            for line = first, math.min(first + rows - 1, #lines) do
                page.lines[#page.lines + 1] = lines[line]
            end
            pages[#pages + 1] = page
        end
    end
    return pages
end

return Reading
