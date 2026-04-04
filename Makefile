.PHONY: test

test:
	@echo ""
	@echo "Running tmux-lsf-status tests..."
	@echo ""
	@chmod +x tests/test_db.sh tests/test_widget.sh tests/test_popup.sh
	@bash tests/test_db.sh && bash tests/test_widget.sh && bash tests/test_popup.sh
