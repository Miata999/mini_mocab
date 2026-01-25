# 6-DOF Tracker Development Changelog

## 2026-01-24: Matplotlib Visualization Crash Fix

### Problem
The tracker GUI would randomly crash after 20-40 seconds of operation.

### Root Cause
The `PoseVisualizer.redraw()` method was calling `fig.canvas.draw()` and `fig.canvas.flush_events()` every 100ms. With the TkAgg backend on Linux, this causes:

1. **Memory accumulation**: Each `canvas.draw()` call allocates memory that isn't fully released
2. **Event queue overflow**: Rapid `flush_events()` calls can overflow the Qt/Tk event queue
3. **Threading conflicts**: Matplotlib isn't fully thread-safe, and updates from the main loop while the canvas is rendering can cause crashes

### Solution: Blitting

Replaced the naive redraw approach with matplotlib's **blitting** technique:

```python
# OLD (crashes after ~30 seconds):
self.fig.canvas.draw()
self.fig.canvas.flush_events()

# NEW (stable):
# 1. Cache background once
self.backgrounds[key] = self.fig.canvas.copy_from_bbox(ax.bbox)

# 2. Fast updates via blitting (most frames)
self.fig.canvas.restore_region(self.backgrounds[key])
ax.draw_artist(line)
self.fig.canvas.blit(ax.bbox)

# 3. Full redraw only every 30 frames for axis rescaling
if self._redraw_count % 30 == 0:
    self.fig.canvas.draw_idle()  # Non-blocking draw
```

### Why Blitting Works

1. **Reduced memory allocation**: Only the line artists are redrawn, not the entire figure
2. **Cached backgrounds**: Static elements (axes, grid, labels) are cached and restored from bitmap
3. **Periodic full redraws**: Axis limits are only recalculated every 30 frames, reducing expensive operations
4. **`draw_idle()` vs `draw()`**: The idle variant schedules the draw for the next event loop iteration, avoiding blocking

### Additional Fixes

1. Added `_closed` flag to prevent drawing on closed figures
2. Added `close()` method for proper resource cleanup
3. Wrapped redraw in try/except to handle edge cases gracefully
4. Used `animated=True` on line objects to opt into blitting

### Testing

- Before fix: Crash after 20-40 seconds
- After fix: Ran for 45+ seconds without crash (tested with timeout)

### Files Modified

- `phase2_tracker.py`: Rewrote `PoseVisualizer` class with blitting

---

## 2026-01-24: Blob Detection Parameter Updates

### Problem
Markers were being lost when:
1. Panel rotated (markers become elliptical)
2. Panel moved closer (markers exceed max area)
3. Panel moved farther (markers below min area)

### Solution

Updated blob detection parameters:

```python
# OLD:
MIN_BLOB_AREA = 50
MAX_BLOB_AREA = 2000

# NEW:
MIN_BLOB_AREA = 20      # Handle distant/thin elliptical markers
MAX_BLOB_AREA = 10000   # Handle close-up markers
```

Added solidity filter to accept ellipses while rejecting noise:

```python
# Solidity = contour_area / convex_hull_area
# Circles: ~0.785 (π/4)
# Ellipses: similar to circles
# Irregular noise: much lower
if solidity > 0.7:
    # Accept as valid marker
```

### Reasoning

- Retroreflective markers appear as circles when viewed head-on
- When tilted, circles project as ellipses
- Solidity is preserved under this projection (ellipse fills its bounding box similarly to a circle)
- Noise/artifacts typically have irregular shapes with low solidity

---

## 2026-01-24: Qt Warning Suppression

### Problem
Console flooded with Qt threading warnings:
```
QObject::moveToThread: Current thread is not the object's thread
Cannot move to target thread
```

### Root Cause
Matplotlib's TkAgg backend and OpenCV's highgui both use Qt internally, and their threading models conflict.

### Solution
Added environment variable before importing matplotlib:

```python
os.environ['QT_LOGGING_RULES'] = '*.debug=false;qt.qpa.*=false'
```

And forced unbuffered output:
```python
sys.stdout = os.fdopen(sys.stdout.fileno(), 'w', buffering=1)
```

### Note
These warnings are harmless - they don't affect functionality. The suppression is purely cosmetic.
