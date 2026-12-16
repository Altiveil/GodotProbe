// Package probeicon draws the GodotProbe mark for both Windows and Wails.
package probeicon

import (
	"bytes"
	"image"
	"image/color"
	"image/png"
	"math"
)

// Render draws at the requested size so small icons keep their own antialiasing.
func Render(size int) *image.NRGBA {
	icon := image.NewNRGBA(image.Rect(0, 0, size, size))
	const samples = 4
	scale := 32.0 / float64(size)
	for y := 0; y < size; y++ {
		for x := 0; x < size; x++ {
			red, green, blue, coverage := 0, 0, 0, 0
			for sy := 0; sy < samples; sy++ {
				for sx := 0; sx < samples; sx++ {
					px := (float64(x) + (float64(sx)+0.5)/samples) * scale
					py := (float64(y) + (float64(sy)+0.5)/samples) * scale
					c := mark(px, py)
					if c.A != 0 {
						red += int(c.R)
						green += int(c.G)
						blue += int(c.B)
						coverage++
					}
				}
			}
			if coverage != 0 {
				icon.SetNRGBA(x, y, color.NRGBA{
					R: uint8(red / coverage), G: uint8(green / coverage), B: uint8(blue / coverage),
					A: uint8(255 * coverage / (samples * samples)),
				})
			}
		}
	}
	return icon
}

func PNG() ([]byte, error) {
	var imageData bytes.Buffer
	if err := png.Encode(&imageData, Render(64)); err != nil {
		return nil, err
	}
	return imageData.Bytes(), nil
}

func mark(x, y float64) color.NRGBA {
	// Rounded tile, drawn in a 32-unit coordinate space.
	tileX := math.Max(math.Abs(x-16)-7.5, 0)
	tileY := math.Max(math.Abs(y-16)-7.5, 0)
	tileDistance := tileX*tileX + tileY*tileY
	if tileDistance > 49 {
		return color.NRGBA{}
	}

	dx, dy := x-15.2, y-15.2
	radiusSquared := dx*dx + dy*dy
	if radiusSquared <= 6.25 || (dx+dy > 0 && dx+dy < 14 && math.Abs(dx-dy) < 1.8) {
		return color.NRGBA{R: 150, G: 233, B: 182, A: 255}
	}
	// The open ring leaves room for the probe to extend into its lower-right gap.
	gap := dx > 0 && dy > 0 && math.Abs(dx-dy) < 4.8
	if radiusSquared >= 43 && radiusSquared <= 88 && !gap {
		return color.NRGBA{R: 232, G: 249, B: 238, A: 255}
	}
	if tileDistance > 35 {
		return color.NRGBA{R: 89, G: 132, B: 113, A: 255}
	}
	shade := uint8((32 - y) / 3)
	return color.NRGBA{R: 24 + shade, G: 65 + shade, B: 54 + shade, A: 255}
}
