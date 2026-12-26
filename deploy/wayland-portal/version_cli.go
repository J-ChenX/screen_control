// Overlay shared by the three Next commands. Handle --version before reading
// configuration, starting a listener or consuming the worker's stdin.
package main

import (
	"encoding/json"
	"os"
)

var nextVersion, nextRevision string

func init() {
	if len(os.Args) == 2 && os.Args[1] == "--version" {
		if err := json.NewEncoder(os.Stdout).Encode(map[string]string{
			"version": nextVersion, "revision": nextRevision,
		}); err != nil {
			os.Exit(1)
		}
		os.Exit(0)
	}
}
