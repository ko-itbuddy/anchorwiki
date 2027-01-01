package main

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"unsafe"
)

var finalPathByHandle = syscall.NewLazyDLL("kernel32.dll").NewProc("GetFinalPathNameByHandleW")

func installedExecutable() (string, error) {
	executable, err := os.Executable()
	if err != nil {
		return "", err
	}
	file, err := os.Open(executable)
	if err != nil {
		return "", err
	}
	defer file.Close()

	// Resolve the actual opened file behind a WinGet alias or directory junction.
	path := make([]uint16, 32768)
	length, _, callErr := finalPathByHandle.Call(file.Fd(), uintptr(unsafe.Pointer(&path[0])), uintptr(len(path)), 0)
	if length == 0 {
		return "", callErr
	}
	if length >= uintptr(len(path)) {
		return "", errors.New("the installed executable path is too long")
	}
	resolved := syscall.UTF16ToString(path[:length])
	if strings.HasPrefix(resolved, `\\?\UNC\`) {
		return `\\` + strings.TrimPrefix(resolved, `\\?\UNC\`), nil
	}
	return strings.TrimPrefix(resolved, `\\?\`), nil
}

func uvOnPath() (string, string) {
	var absolute []string
	var uv string
	for _, dir := range filepath.SplitList(os.Getenv("PATH")) {
		if !filepath.IsAbs(dir) {
			continue
		}
		absolute = append(absolute, dir)
		if uv == "" {
			candidate := filepath.Join(dir, "uv.exe")
			if info, err := os.Stat(candidate); err == nil && info.Mode().IsRegular() {
				uv = candidate
			}
		}
	}
	return uv, strings.Join(absolute, string(os.PathListSeparator))
}

func run() error {
	executable, err := installedExecutable()
	if err != nil {
		return fmt.Errorf("gye: find the installed package: %w", err)
	}
	script := filepath.Join(filepath.Dir(executable), "scripts", "gye.py")
	uv, path := uvOnPath()
	if uv == "" {
		return errors.New("gye needs uv on PATH: https://docs.astral.sh/uv/")
	}
	// The Python shim handles the project cache and normal command dispatch.
	// A separate argv entry for every argument avoids batch expansion.
	args := []string{"--no-config", "run", "--no-project", "--python", ">=3.11",
		"--", "python", "-I", "-X", "utf8", script, "--gye-windows-shim"}
	command := exec.Command(uv, append(args, os.Args[1:]...)...)
	command.Stdin, command.Stdout, command.Stderr = os.Stdin, os.Stdout, os.Stderr
	command.Env = append(command.Environ(), "PATH="+path, "NoDefaultCurrentDirectoryInExePath=1")
	return command.Run()
}

func main() {
	if err := run(); err != nil {
		var failure *exec.ExitError
		if errors.As(err, &failure) {
			os.Exit(failure.ExitCode())
		}
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
