.PHONY: test

test:
	@echo ""
	@echo "Running tmux-lsf-status tests..."
	@echo ""
	@python3 -m unittest discover -s tests -p "test_*.py" -v
