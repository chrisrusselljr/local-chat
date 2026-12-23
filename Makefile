.PHONY: dev test build install package release

dev: ## Run from source in a browser, with separate data
	LOCAL_CHAT_HOME="$${LOCAL_CHAT_HOME:-$$HOME/.local-chat-dev}" python3 -B -m localchat --port 8091

test: build/webview ## Run the tests, a few at a time in parallel
	@python3 tests/parallel.py

build/webview: tests/ui/webview.swift
	@mkdir -p build && swiftc $< -o $@

build: ## Build build/Local Chat.app
	macos/build.sh

install: ## Build, then install in /Applications
	macos/build.sh --install

package: ## Build the zip people download
	macos/build.sh --zip

release: ## Test, build and publish the version in Info.plist: make release NOTES=notes.md
	macos/release.sh "$(NOTES)"
