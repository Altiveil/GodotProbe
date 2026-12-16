//go:build standalone

package main

import _ "embed"

//go:embed standalone-runtime.zip
var compiledRuntime []byte

func init() {
	embeddedRuntime = compiledRuntime
}
