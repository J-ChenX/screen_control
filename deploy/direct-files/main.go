package main

import (
	"encoding/json"
	"os"
	"screencontrol.local/screen-control/internal/g0files"
)

func main() {
	if err := g0files.RunDirect(); err != nil {
		_ = json.NewEncoder(os.Stdout).Encode(g0files.DirectEvent{State: "error", Message: err.Error()})
		os.Exit(1)
	}
}
