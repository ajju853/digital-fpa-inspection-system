/**
 * AI Shift Brief — blueprint p.06 phone 2 (Daylight, MR). Deterministic
 * SQL stats rendered as LOCKED tiles (integers straight from the
 * server, never parsed out of prose, never LLM-counted) above an
 * editable-prose DRAFT card. Copy hands the draft text to the
 * handover remarks for human review/edit — nothing is auto-saved or
 * auto-acknowledged. Hidden entirely when AI_ENABLED=0; offline/503
 * is a calm retry, handover work is never blocked. All labels i18n.
 */
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, Text, View } from 'react-native';
import { useFocusEffect } from 'expo-router';
import { useApp } from '../lib/store';
import { hasAnyRole } from '../lib/roles';
import { C, FONT, R, S } from '../theme';
import { Icon } from '../components/icons';
import {
  AiHealthState, AiShiftBrief, classifyAiError, draftShiftBrief,
  fetchAiHealth, lockedStatTiles, shouldShowCopilotEntry,
} from './aiApi';

export function ShiftBriefCard({ handoverId, onCopyToHandover }: {
  handoverId?: string;
  /** Receives the draft prose for the editable handover notes. */
  onCopyToHandover?: (draftText: string) => void;
}) {
  const { t, lang, user } = useApp();
  const [health, setHealth] = useState<AiHealthState>({ kind: 'loading' });
  const [brief, setBrief] = useState<AiShiftBrief | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ kind: string; code: string } | null>(null);
  const [copied, setCopied] = useState(false);
  const [forbidden, setForbidden] = useState(false);
  const genRef = useRef(0);
  const busyRef = useRef(false);

  useEffect(() => {
    let alive = true;
    fetchAiHealth().then((h) => { if (alive) setHealth(h); });
    return () => { alive = false; };
  }, []);
  // Recovery without remount: after re-login (auth) or Wi-Fi/model
  // returning (offline/unavailable), returning to this screen
  // re-probes instead of leaving the card stuck with no button.
  const healthRef = useRef(health);
  healthRef.current = health;
  const errorRef = useRef(error);
  errorRef.current = error;
  useFocusEffect(useCallback(() => {
    let alive = true;
    const stale = (healthRef.current.kind !== 'enabled'
      && healthRef.current.kind !== 'loading')
      || errorRef.current?.kind === 'auth';
    if (stale) {
      fetchAiHealth(true).then((h) => {
        if (!alive) return;
        setHealth(h);
        if (h.kind === 'enabled') setError(null);
      });
    }
    return () => { alive = false; };
  }, []));

  // A brief drafted for one handover/language must never be copied
  // into another: reset on switch, and drop in-flight results that
  // land after the switch (genRef).
  useEffect(() => {
    genRef.current += 1;
    setBrief(null); setCopied(false); setError(null); setBusy(false);
  }, [handoverId, lang]);

  const generate = useCallback(async () => {
    if (busyRef.current) return;
    busyRef.current = true;
    const gen = ++genRef.current;
    setBusy(true); setError(null); setCopied(false);
    try {
      const h = await fetchAiHealth(true);
      if (gen !== genRef.current) return;
      setHealth(h);
      if (h.kind === 'disabled') return;
      if (h.kind === 'auth') { setError({ kind: h.kind, code: h.code }); return; }
      if (h.kind === 'offline' || h.kind === 'unavailable') {
        setError({ kind: h.kind, code: h.code });
        return;
      }
      const next = await draftShiftBrief({ handoverId, language: lang });
      if (gen !== genRef.current) return;
      setBrief(next);
    } catch (e) {
      if (gen !== genRef.current) return;
      const { kind, code } = classifyAiError(e);
      if (kind === 'disabled') setHealth({ kind: 'disabled' });
      // 403 (role changed / not QE-QM): hide cleanly, no dead card.
      else if (kind === 'forbidden') setForbidden(true);
      // 401: re-login copy below, no retry loop. Timeout gets its
      // own copy via the generic setError path (kind preserved).
      else if (kind === 'auth') setError({ kind, code });
      else setError({ kind, code });
    } finally { busyRef.current = false; if (gen === genRef.current) setBusy(false); }
  }, [busy, handoverId, lang]);

  // Shop-floor rule: no AI, no card — zero dead buttons. Backend
  // shift-brief is QE/QM-only (_require_roles), so Admin (who can
  // view handover read-only) never gets a card that only 403s.
  if (forbidden) return null;
  if (!hasAnyRole(user, ['QUALITY_ENGINEER', 'QUALITY_MANAGER'])) return null;
  if (!shouldShowCopilotEntry(health)) return null;

  const tiles = brief ? lockedStatTiles(brief.stats) : [];
  // Health already says auth (401/403): show re-login copy at once
  // and offer no Generate/Retry button that can only fail again.
  const authBlocked = health.kind === 'auth' || error?.kind === 'auth';
  const shownError = error ?? (health.kind === 'auth'
    ? { kind: health.kind, code: health.code } : null);

  return (
    <View style={{
      backgroundColor: C.card, borderRadius: R.card, borderWidth: 1,
      borderColor: C.border, padding: S.md, marginBottom: S.md,
    }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm }}>
        <View style={{
          width: 38, height: 38, borderRadius: R.ctrl,
          backgroundColor: C.primaryTint, alignItems: 'center', justifyContent: 'center',
        }}>
          <Icon name="intelligence" size={20} color={C.primaryDeep} />
        </View>
        <Text accessibilityRole="header" style={{
          color: C.text, fontSize: 16, fontFamily: FONT.heading,
          fontWeight: '700', flex: 1, minWidth: 0, lineHeight: 20,
        }}>{t('ai.shiftBriefTitle')}</Text>
        <View style={{
          backgroundColor: C.amberBg, borderWidth: 1, borderStyle: 'dashed',
          borderColor: C.amber, borderRadius: R.pill,
          paddingHorizontal: 9, paddingVertical: 3,
        }}>
          <Text style={{
            color: C.amberDark, fontSize: 11, fontFamily: FONT.semibold,
            fontWeight: '600', letterSpacing: 0.5,
          }}>{t('ai.draft')}</Text>
        </View>
      </View>
      <Text style={{ color: C.muted, fontSize: 13.5, lineHeight: 19, marginTop: 6 }}>
        {t('ai.shiftBriefHint')}
      </Text>

      {brief ? (
        <>
          {tiles.length > 0 ? (
          <View style={{
            backgroundColor: C.obsidian, borderRadius: R.card,
            padding: S.md, marginTop: S.md,
          }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
              <Icon name="lock" size={13} color="#DCFF00" />
              <Text style={{
                color: '#DCFF00', fontSize: 11, letterSpacing: 0.8,
                fontFamily: FONT.monoSemibold, flex: 1,
              }}>{t('ai.shiftSqlMetrics')}</Text>
            </View>
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: S.sm, marginTop: S.sm }}>
              {tiles.map((tile) => (
                <View key={tile.key} accessible
                  accessibilityLabel={`${t(tile.labelKey)}: ${tile.value}`}
                  style={{
                    minWidth: '30%', flexGrow: 1, minHeight: 72,
                    backgroundColor: '#1E201E', borderRadius: R.ctrl,
                    borderWidth: 1, borderColor: '#2E332E',
                    alignItems: 'center', justifyContent: 'center',
                    paddingVertical: 8, paddingHorizontal: 6,
                  }}>
                  <Text style={{
                    color: '#FFFFFF', fontSize: 20, fontFamily: FONT.monoSemibold,
                    fontVariant: ['tabular-nums'],
                  }}>{tile.value}</Text>
                  <Text style={{
                    color: '#B0B5B0', fontSize: 11, textAlign: 'center',
                    lineHeight: 14, marginTop: 2,
                  }}>{t(tile.labelKey)}</Text>
                </View>
              ))}
            </View>
          </View>
          ) : null}

          <View style={{
            borderWidth: 1.5, borderStyle: 'dashed', borderColor: C.amber,
            backgroundColor: C.amberBg, borderRadius: R.card,
            padding: S.md, marginTop: S.md,
          }}>
            <Text style={{
              color: C.amberDark, fontSize: 11.5, letterSpacing: 0.6,
              fontFamily: FONT.semibold, fontWeight: '600', marginBottom: 6,
            }}>{t('ai.shiftDraftSummary')}</Text>
            <Text style={{ color: C.text, fontSize: 14.5, lineHeight: 21 }}>
              {brief.draftText}
            </Text>
            {brief.citations.length > 0 ? (
              <Text style={{
                color: C.muted, fontSize: 12, lineHeight: 17, marginTop: S.sm,
              }}>
                {`${t('ai.verifiedSources', { count: brief.citations.length })}: `
                  + brief.citations.map((c) => `[${c.tag}] ${c.title}`).join(' · ')}
              </Text>
            ) : null}
          </View>
          <Text style={{ color: C.muted, fontSize: 12.5, lineHeight: 17, marginTop: S.sm }}>
            {t('ai.shiftLockedNote')}
          </Text>
          {onCopyToHandover ? (
          <Pressable accessibilityRole="button" accessibilityLabel={t('ai.shiftCopy')}
            onPress={() => { onCopyToHandover(brief.draftText); setCopied(true); }}
            style={({ pressed }) => ({
              minHeight: 56, borderRadius: R.pill, backgroundColor: C.primary,
              alignItems: 'center', justifyContent: 'center', marginTop: S.md,
              paddingHorizontal: S.md, opacity: pressed ? 0.85 : 1,
            })}>
            <Text style={{
              color: C.onPrimary, fontSize: 15, fontFamily: FONT.heading,
              fontWeight: '700', textAlign: 'center',
            }}>{t('ai.shiftCopy')}</Text>
          </Pressable>
          ) : null}
          {copied ? (
            <Text accessibilityLiveRegion="polite" style={{
              color: C.okDark, fontSize: 13, lineHeight: 18, marginTop: S.sm,
              fontFamily: FONT.semibold, fontWeight: '600',
            }}>{t('ai.shiftCopied')}</Text>
          ) : null}
        </>
      ) : null}

      {shownError ? (
        <View style={{ marginTop: S.md }}>
          <Text accessibilityLiveRegion="polite" style={{
            color: C.text, fontSize: 14, fontFamily: FONT.heading, fontWeight: '700',
          }}>{shownError.kind === 'offline' ? t('ai.offlineTitle')
            : shownError.kind === 'unavailable' ? t('ai.unavailableTitle')
              : shownError.kind === 'auth' ? t('ai.authTitle')
                : shownError.kind === 'timeout' ? t('ai.timeoutTitle')
                  : t('ai.genericError')}</Text>
          {shownError.kind === 'offline' || shownError.kind === 'unavailable' ? (
            <Text style={{ color: C.muted, fontSize: 13.5, lineHeight: 19, marginTop: 4 }}>
              {shownError.kind === 'offline' ? t('ai.offlineBody') : t('ai.unavailableBody')}
            </Text>
          ) : shownError.kind === 'auth' ? (
            <Text style={{ color: C.muted, fontSize: 13.5, lineHeight: 19, marginTop: 4 }}>
              {t('ai.authBody')}
            </Text>
          ) : shownError.kind === 'timeout' ? (
            <Text style={{ color: C.muted, fontSize: 13.5, lineHeight: 19, marginTop: 4 }}>
              {t('ai.timeoutBody')}
            </Text>
          ) : shownError.kind === 'rate_limited' ? (
            <Text style={{ color: C.muted, fontSize: 13.5, lineHeight: 19, marginTop: 4 }}>
              {t('ai.rateLimited')}
            </Text>
          ) : null}
          <Text style={{
            color: C.faint, fontSize: 11.5, fontFamily: FONT.mono, marginTop: 6,
          }}>{t('ai.statusLine', { code: shownError.code })}</Text>
        </View>
      ) : null}

      {!authBlocked ? (
      <Pressable accessibilityRole="button"
        accessibilityLabel={error ? t('ai.retry') : t('ai.shiftGenerate')}
        accessibilityState={{ disabled: busy, busy }} disabled={busy}
        onPress={generate}
        style={({ pressed }) => ({
          minHeight: 56, borderRadius: R.pill, marginTop: S.md,
          backgroundColor: brief ? C.surfaceMuted : C.primary,
          borderWidth: 1, borderColor: brief ? C.border : C.primary,
          alignItems: 'center', justifyContent: 'center',
          flexDirection: 'row', gap: S.sm, paddingHorizontal: S.md,
          opacity: busy ? 0.6 : pressed ? 0.85 : 1,
        })}>
        {busy ? <ActivityIndicator color={brief ? C.text : C.onPrimary} /> : null}
        <Text style={{
          color: brief ? C.text : C.onPrimary, fontSize: 15,
          fontFamily: FONT.heading, fontWeight: '700', textAlign: 'center',
        }}>{busy ? t('ai.shiftGenerating') : error ? t('ai.retry') : t('ai.shiftGenerate')}</Text>
      </Pressable>
      ) : null}
    </View>
  );
}
