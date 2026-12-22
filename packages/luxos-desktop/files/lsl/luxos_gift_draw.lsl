# Drawing of the gift window (luxos-gift): night sky with hills, the gift box, snow and confetti.
# The scene is SCENE_W x SCENE_H units and scales with the window.
load math, random
load cairo
load luxos_tour_draw as shapes

SCENE_W = 760.0
SCENE_H = 560.0
BOX_X = 280.0
BOX_Y = 250.0
BOX_W = 200.0
BOX_H = 150.0
RED = [0.83, 0.16, 0.22]
DARK_RED = [0.62, 0.09, 0.16]
GOLD = [1.0, 0.82, 0.38]
DARK_GOLD = [0.87, 0.62, 0.2]
CONFETTI = [[1.0, 0.82, 0.38], [0.9, 0.25, 0.32], [0.36, 0.72, 1.0], [0.45, 0.85, 0.55], [1.0, 1.0, 1.0]]

function scale_to(cr, width, height):
    size = max(width / SCENE_W, height / SCENE_H)
    call cairo.translate(cr, (width - SCENE_W * size) / 2.0, (height - SCENE_H * size) / 2.0)
    return cairo.scale(cr, size, size)
end

function gradient(cr, y0, y1, top, bottom):
    return shapes.fill_pattern(cr, shapes.vgrad(y0, y1, shapes.rgba(top), shapes.rgba(bottom)))
end

function draw_sky(cr):
    call cairo.rectangle(cr, 0.0, 0.0, SCENE_W, SCENE_H)
    call gradient(cr, 0.0, SCENE_H, [0.04, 0.07, 0.2], [0.24, 0.3, 0.55])
    for i in range(60):
        call cairo.arc(cr, Float((i * 137) % 760), Float((i * 89) % 330), 0.6 + Float(i % 3) * 0.4, 0.0, 6.2832)
        call cairo.set_source_rgba(cr, 1.0, 1.0, 1.0, 0.25 + Float(i % 4) * 0.15)
        call cairo.fill(cr)
    end
    call hill(cr, 410.0, 40.0, [0.62, 0.7, 0.88])
    call hill(cr, 440.0, -34.0, [0.9, 0.94, 1.0])
    return 0
end

function hill(cr, y, bend, color):
    call cairo.move_to(cr, 0.0, y)
    call cairo.curve_to(cr, 250.0, y - bend, 510.0, y + bend, SCENE_W, y - bend)
    call cairo.line_to(cr, SCENE_W, SCENE_H)
    call cairo.line_to(cr, 0.0, SCENE_H)
    call cairo.close_path(cr)
    return gradient(cr, y, SCENE_H, color, [0.72, 0.79, 0.95])
end

# ---- the box ----------------------------------------------------------------------------------------------------

# time = seconds since the start, opening = 0 (closed) to 1 (the lid is gone)
function draw_box(cr, time, opening):
    call draw_shadow(cr)
    if opening > 0.0:
        call draw_light(cr, opening)
    end
    wobble = 0.0
    if opening == 0.0 and time % 3.0 < 0.7:
        wobble = 0.03 * math.sin(time * 28.0)
    end
    call cairo.save(cr)
    call cairo.translate(cr, SCENE_W / 2.0, BOX_Y + BOX_H)
    call cairo.rotate(cr, wobble)
    call cairo.translate(cr, 0.0 - SCENE_W / 2.0, 0.0 - BOX_Y - BOX_H)
    call wrapped(cr, BOX_X, BOX_Y, BOX_W, BOX_H, 8.0)
    call draw_lid(cr, opening)
    return cairo.restore(cr)
end

function draw_shadow(cr):
    call cairo.save(cr)
    call cairo.translate(cr, SCENE_W / 2.0, BOX_Y + BOX_H)
    call cairo.scale(cr, 1.0, 0.12)
    call cairo.arc(cr, 0.0, 0.0, 130.0, 0.0, 6.2832)
    call cairo.set_source_rgba(cr, 0.1, 0.14, 0.32, 0.35)
    call cairo.fill(cr)
    return cairo.restore(cr)
end

function wrapped(cr, x, y, w, h, radius):
    call cairo.rounded_rectangle(cr, x, y, w, h, radius)
    call gradient(cr, y, y + h, RED, DARK_RED)
    call cairo.rectangle(cr, x + w / 2.0 - 16.0, y, 32.0, h)
    return gradient(cr, y, y + h, GOLD, DARK_GOLD)
end

function draw_lid(cr, opening):
    if opening >= 1.0:
        return 0
    end
    lift = opening * opening
    call cairo.save(cr)
    call cairo.translate(cr, SCENE_W / 2.0 + 260.0 * opening, BOX_Y - 330.0 * lift)
    call cairo.rotate(cr, 2.4 * opening)
    call wrapped(cr, -112.0, -36.0, 224.0, 40.0, 7.0)
    call bow(cr, -1.0)
    call bow(cr, 1.0)
    call cairo.arc(cr, 0.0, -42.0, 11.0, 0.0, 6.2832)
    call cairo.set_source_rgba(cr, DARK_GOLD[0], DARK_GOLD[1], DARK_GOLD[2], 1.0)
    call cairo.fill(cr)
    return cairo.restore(cr)
end

function bow(cr, side):
    call cairo.move_to(cr, 0.0, -40.0)
    call cairo.curve_to(cr, side * 20.0, -100.0, side * 84.0, -92.0, side * 66.0, -58.0)
    call cairo.curve_to(cr, side * 56.0, -38.0, side * 20.0, -36.0, 0.0, -40.0)
    return gradient(cr, -95.0, -36.0, GOLD, DARK_GOLD)
end

function draw_light(cr, opening):
    for i in range(9):
        angle = (Float(i) - 4.0) * 0.24
        call cairo.save(cr)
        call cairo.translate(cr, SCENE_W / 2.0, BOX_Y + 20.0)
        call cairo.rotate(cr, angle)
        call cairo.move_to(cr, -8.0, 0.0)
        call cairo.line_to(cr, -34.0, -420.0 * opening)
        call cairo.line_to(cr, 34.0, -420.0 * opening)
        call cairo.line_to(cr, 8.0, 0.0)
        call cairo.close_path(cr)
        call cairo.set_source_rgba(cr, 1.0, 0.9, 0.6, 0.16 * opening)
        call cairo.fill(cr)
        call cairo.restore(cr)
    end
    return 0
end

# ---- snow and confetti ------------------------------------------------------------------------------------------

function between(low, high):
    return low + (high - low) * random.random()
end

function snowflake(y):
    return {"x": between(0.0, SCENE_W), "y": y, "speed": between(25.0, 70.0), "size": between(1.2, 3.6),
            "phase": between(0.0, 6.28)}
end

function snowfall(count):
    return [snowflake(between(-20.0, SCENE_H)) for i in range(count)]
end

# Flakes that reach the ground start again at the top
function move_snow(flakes, step):
    for flake in flakes:
        flake["phase"] = flake["phase"] + step
        flake["x"] = flake["x"] + math.sin(flake["phase"]) * 14.0 * step
        flake["y"] = flake["y"] + flake["speed"] * step
        if flake["y"] > SCENE_H + 5.0:
            flake["y"] = -5.0
            flake["x"] = between(0.0, SCENE_W)
        end
    end
    return 0
end

function draw_snow(cr, flakes):
    call cairo.set_source_rgba(cr, 1.0, 1.0, 1.0, 0.8)
    for flake in flakes:
        call cairo.new_path(cr)
        call cairo.arc(cr, flake["x"], flake["y"], flake["size"], 0.0, 6.2832)
        call cairo.fill(cr)
    end
    return 0
end

function burst(count):
    return [{"x": SCENE_W / 2.0 + between(-60.0, 60.0), "y": BOX_Y, "dx": between(-260.0, 260.0),
             "dy": between(-620.0, -240.0), "turn": between(0.0, 6.28), "color": CONFETTI[i % len(CONFETTI)]} for i in range(count)]
end

# Pieces still on the screen
function move_confetti(pieces, step):
    for piece in pieces:
        piece["dy"] = piece["dy"] + 420.0 * step
        piece["x"] = piece["x"] + piece["dx"] * step
        piece["y"] = piece["y"] + piece["dy"] * step
        piece["turn"] = piece["turn"] + 5.0 * step
    end
    return [piece for piece in pieces if piece["y"] < SCENE_H + 10.0]
end

function draw_confetti(cr, pieces):
    for piece in pieces:
        color = piece["color"]
        call cairo.save(cr)
        call cairo.translate(cr, piece["x"], piece["y"])
        call cairo.rotate(cr, piece["turn"])
        call cairo.rectangle(cr, -5.0, -3.0, 10.0, 2.0 + 4.0 * abs(math.sin(piece["turn"])))
        call cairo.set_source_rgba(cr, color[0], color[1], color[2], 1.0)
        call cairo.fill(cr)
        call cairo.restore(cr)
    end
    return 0
end
