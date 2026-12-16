package main

import (
	"fmt"
	"image"
	"os"
	"regexp"
	"strconv"
	"strings"

	"github.com/tc-hib/winres"
	"github.com/tc-hib/winres/version"

	"godotprobe.local/desktop/internal/probeicon"
)

func main() {
	if err := writeResources(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

func writeResources() error {
	content, err := os.ReadFile("version.txt")
	if err != nil {
		return err
	}
	release := strings.TrimSpace(string(content))
	if !regexp.MustCompile(`^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$`).MatchString(release) {
		return fmt.Errorf("invalid application version %q", release)
	}

	var numbers [4]uint16
	for index, part := range strings.Split(release, ".") {
		number, err := strconv.ParseUint(part, 10, 16)
		if err != nil {
			return fmt.Errorf("Windows version component %q: %w", part, err)
		}
		numbers[index] = uint16(number)
	}

	info := version.Info{FileVersion: numbers, ProductVersion: numbers, Type: version.App}
	for key, value := range map[string]string{
		version.CompanyName:      "Altiveil",
		version.ProductName:      "GodotProbe",
		version.FileDescription:  "Altiveil GodotProbe",
		version.FileVersion:      release,
		version.ProductVersion:   release,
		version.OriginalFilename: "GodotProbe.exe",
	} {
		info.Set(version.LangDefault, key, value)
	}
	resources := winres.ResourceSet{}
	resources.SetVersionInfo(info)
	var images []image.Image
	for _, size := range []int{16, 20, 24, 32, 40, 48, 64, 96, 128, 256} {
		images = append(images, probeicon.Render(size))
	}
	icon, err := winres.NewIconFromImages(images)
	if err != nil {
		return err
	}
	if err := resources.SetIcon(winres.ID(1), icon); err != nil {
		return err
	}
	file, err := os.Create("app_windows_amd64.syso")
	if err != nil {
		return err
	}
	if err := resources.WriteObject(file, winres.ArchAMD64); err != nil {
		file.Close()
		return err
	}
	return file.Close()
}
