import { expect, test } from 'vitest';

import { formatCron, formatScheduledTime } from '../routineUtils.jsx';

test('humanizes daily schedules with a friendly time', () => {
    expect(formatCron('0 9 * * *')).toBe('Daily at 9 AM');
    expect(formatCron('30 14 * * *')).toBe('Daily at 2:30 PM');
    expect(formatCron('0 0 * * *')).toBe('Daily at 12 AM');
});

test('humanizes weekday / weekend / single-day schedules', () => {
    expect(formatCron('0 9 * * 1-5')).toBe('Weekdays at 9 AM');
    expect(formatCron('0 9 * * 0,6')).toBe('Weekends at 9 AM');
    expect(formatCron('0 9 * * 1')).toBe('Mon at 9 AM');
});

test('humanizes sub-hour and hourly cadences', () => {
    expect(formatCron('* * * * *')).toBe('Every minute');
    expect(formatCron('*/15 * * * *')).toBe('Every 15 minutes');
    expect(formatCron('0 * * * *')).toBe('Every hour');
    expect(formatCron('0 */6 * * *')).toBe('Every 6 hours');
});

test('humanizes monthly schedules', () => {
    expect(formatCron('0 0 1 * *')).toBe('Monthly on the 1st at 12 AM');
});

test('never leaks raw cron: empty is a dash, unparseable is "Custom schedule"', () => {
    expect(formatCron('')).toBe('-');
    expect(formatCron('not a cron')).toBe('Custom schedule');
    expect(formatCron('15 10 3 6 2')).toBe('Custom schedule'); // specific month — not modeled
});

test('formats a scheduled instant in the given timezone', () => {
    // Match the parts, not the exact string: spacing and layout depend on the
    // runtime's locale data.
    const utc = formatScheduledTime('2027-01-01T00:00:00Z', 'UTC');
    expect(utc).toMatch(/2027/);
    expect(utc).toMatch(/(12|00):00/);
    expect(utc).toMatch(/UTC/);

    const chicago = formatScheduledTime('2027-01-01T00:00:00Z', 'America/Chicago');
    expect(chicago).toMatch(/2026/);
    expect(chicago).toMatch(/(6|18):00/);
    expect(chicago).toMatch(/CST|GMT-6/);
});

test('formats a scheduled instant without throwing on an unknown timezone', () => {
    expect(formatScheduledTime('2027-01-01T00:00:00Z', 'Not/AZone')).toMatch(/2027|2026/);
});

test('formats nothing for a missing or invalid timestamp', () => {
    expect(formatScheduledTime(null, 'UTC')).toBe('');
    expect(formatScheduledTime('not a date', 'UTC')).toBe('');
});
