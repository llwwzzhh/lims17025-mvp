import { describe, expect, it, vi } from 'vitest';
import { dialogFocusableElements, handleDialogKeydown } from './dialogAccessibility';

describe('dialog keyboard accessibility', () => {
  it('collects enabled controls and skips disabled controls', () => {
    const dialog = document.createElement('div');
    dialog.innerHTML = '<button>First</button><button disabled>Disabled</button><input aria-label="Value"><a href="/help">Help</a>';
    expect(dialogFocusableElements(dialog)).toHaveLength(3);
  });

  it('closes the dialog on Escape', () => {
    const dialog = document.createElement('div');
    const close = vi.fn();
    const event = new KeyboardEvent('keydown', { key: 'Escape', cancelable: true });
    handleDialogKeydown(dialog, event, close);
    expect(close).toHaveBeenCalledOnce();
    expect(event.defaultPrevented).toBe(true);
  });

  it('wraps Shift+Tab from the first control to the last control', () => {
    const dialog = document.createElement('div');
    dialog.innerHTML = '<button>First</button><button>Last</button>';
    document.body.appendChild(dialog);
    const [first, last] = dialogFocusableElements(dialog);
    first.focus();
    const event = new KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, cancelable: true });
    handleDialogKeydown(dialog, event, () => undefined);
    expect(document.activeElement).toBe(last);
    expect(event.defaultPrevented).toBe(true);
    dialog.remove();
  });

  it('wraps Tab from the last control to the first control', () => {
    const dialog = document.createElement('div');
    dialog.innerHTML = '<button>First</button><button>Last</button>';
    document.body.appendChild(dialog);
    const [first, last] = dialogFocusableElements(dialog);
    last.focus();
    const event = new KeyboardEvent('keydown', { key: 'Tab', cancelable: true });
    handleDialogKeydown(dialog, event, () => undefined);
    expect(document.activeElement).toBe(first);
    expect(event.defaultPrevented).toBe(true);
    dialog.remove();
  });
});
