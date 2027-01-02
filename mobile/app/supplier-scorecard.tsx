/** Supplier scorecard + SCAR view (SQM Phase 3 stack route,
 * 5 tabs unchanged). Read-only on mobile: scorecard config,
 * SCAR issue/reply/close stay QE/QM web flows. Null metrics
 * render "No Data" — zero/below-min lots, never a fake score.
 * Obsidian industrial: 38 back + VIEW pill, 4-col tier hero
 * counted from the fetched cards, DEMO thresholds badge. */
import React, { useCallback, useState } from 'react';
import { Pressable, RefreshControl, ScrollView, Text, View } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useApp } from '../src/lib/store';
import { canViewSqmReports } from '../src/lib/roles';
import { goBackOrHome } from '../src/lib/navigation';
import { useTheme } from '../src/lib/themeContext';
import {
  Card, ErrorBox, GhostButton, Screen, Skeleton,
} from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, FONT, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import {
  decidedLotsKey, fetchScars, fetchScorecards, fmtMetric,
  moreLotsToRateKey, openScarsKey, ratingProgress,
  type QualityTier, type Scar, type Scorecard,
} from '../src/lib/sqm';

const text = (fontSize: number, lineHeight: number) => ({
  fontSize, lineHeight, includeFontPadding: false as const,
});

/** PPM with Indian digit grouping (20,000 / 1,00,000); null stays
 * honest No Data. Backend rounds to 1dp, so keep at most 1dp. */
function fmtPpm(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return 'No Data';
  return new Intl.NumberFormat('en-IN', {
    maximumFractionDigits: 1,
  }).format(v);
}

/** PPM tone: >0 amber, red ONLY for CRITICAL tier, 0 neutral. */
function ppmTone(v: number | null | undefined, tier: QualityTier): string {
  if (v === null || v === undefined || Number.isNaN(v)) return C.muted;
  if (v > 0) return tier === 'CRITICAL' ? C.ngDark : C.amberDark;
  return C.text;
}

/** Tier pill semantics: A green, B lime, C amber, CRITICAL red,
 * UNRATED grey — never lime for a warning state. */
function tierPill(tier: QualityTier) {
  switch (tier) {
    case 'A':
      return { bg: C.okBg, border: C.ok, fg: C.okDark };
    case 'B':
      return { bg: C.primaryTint, border: C.primary, fg: C.primaryDeep };
    case 'C':
      return { bg: C.amberBg, border: C.amber, fg: C.amberDark };
    case 'CRITICAL':
      return { bg: C.ngBg, border: C.ng, fg: C.ngDark };
    default: // UNRATED
      return { bg: C.slateBg, border: C.border, fg: C.muted };
  }
}

function Header({ subtitle }: { subtitle: string }) {
  const { t } = useApp();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  return (
    <View style={{
      flexDirection: 'row', alignItems: 'center', gap: 10,
      paddingHorizontal: S.md, paddingTop: insets.top + 8,
      paddingBottom: 6,
    }}>
      <Pressable accessibilityRole="button" accessibilityLabel={t('ui.goBack')}
        hitSlop={6} onPress={() => goBackOrHome(router)}
        style={({ pressed }) => ({
          width: 38, height: 38, borderRadius: 12, flexShrink: 0,
          backgroundColor: C.card, borderWidth: 1,
          borderColor: C.border, alignItems: 'center',
          justifyContent: 'center', opacity: pressed ? 0.8 : 1,
        })}>
        <Icon name="arrowLeft" size={18} color={C.text} />
      </Pressable>
      {/* Title truncates first so the VIEW pill never clips at 360px. */}
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text accessibilityRole="header" numberOfLines={1}
          ellipsizeMode="tail" style={{
            color: C.text, fontFamily: FONT.heading, ...text(19, 24),
            letterSpacing: -0.35,
          }}>{t('scorecard.title')}</Text>
        <Text numberOfLines={1} ellipsizeMode="tail" style={{
          color: C.muted, ...text(10.5, 14),
        }}>{subtitle}</Text>
      </View>
      <View accessible
        accessibilityLabel={t('scorecard.viewOnlyA11y')}
        style={{
          flexDirection: 'row', alignItems: 'center', gap: 5,
          flexShrink: 0,
          borderRadius: 999, borderWidth: 1, borderColor: C.border,
          backgroundColor: C.surfaceMuted,
          paddingHorizontal: 10, paddingVertical: 5,
        }}>
        <Icon name="eye" size={13} color={C.muted} />
        <Text numberOfLines={1} style={{
          color: C.muted, fontFamily: FONT.mono, letterSpacing: 0.8,
          ...text(10.5, 14),
        }}>{t('scorecard.viewPill')}</Text>
      </View>
    </View>
  );
}

/** Section header + tabular count pill so totals scan instantly. */
function SectionHeader({ title, count, marginTop }: {
  title: string; count: number | string; marginTop?: number;
}) {
  return (
    <View style={{
      flexDirection: 'row', alignItems: 'center', gap: 8,
      marginTop: marginTop ?? 16, marginBottom: 2,
    }}>
      <Text accessibilityRole="header" style={{
        color: C.text, fontFamily: FONT.heading, ...text(16, 21),
      }}>{title}</Text>
      <View style={{
        borderRadius: 999, borderWidth: 1, borderColor: C.border,
        backgroundColor: C.surfaceMuted,
        paddingHorizontal: 8, paddingVertical: 1,
      }}>
        <Text style={{
          color: C.muted, fontFamily: FONT.mono,
          fontVariant: ['tabular-nums'], ...text(11, 15),
        }}>{count}</Text>
      </View>
    </View>
  );
}

/** Compact horizontal empty row: 40px icon tile + title/hint.
 * No duplicate read-only pill — the header VIEW pill says it once. */
function FramedEmpty({ icon, title, hint }: {
  icon: 'analytics' | 'clipboard'; title: string; hint: string;
}) {
  return (
    <View accessible accessibilityLabel={`${title}. ${hint}`}
      style={{
        flexDirection: 'row', alignItems: 'center', gap: 12,
        backgroundColor: C.card, borderWidth: 1,
        borderColor: C.border, borderRadius: 16,
        paddingHorizontal: 14, paddingVertical: 12,
        marginTop: S.sm,
      }}>
      <View style={{
        width: 40, height: 40, borderRadius: 12, flexShrink: 0,
        backgroundColor: C.surfaceMuted, borderWidth: 1,
        borderColor: C.border, alignItems: 'center',
        justifyContent: 'center',
      }}>
        <Icon name={icon} size={20} color={C.muted} />
      </View>
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text style={{
          color: C.text, fontFamily: FONT.heading, ...text(15, 19),
        }}>{title}</Text>
        <Text style={{
          color: C.muted, marginTop: 2, ...text(12.5, 17),
        }}>{hint}</Text>
      </View>
    </View>
  );
}

export default function SupplierScorecard() {
  const { user, t } = useApp();
  const insets = useSafeAreaInsets();
  const { isDaylight } = useTheme();
  const [cards, setCards] = useState<Scorecard[] | null>(null);
  const [scars, setScars] = useState<Scar[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [disclaimerExpanded, setDisclaimerExpanded] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    if (!canViewSqmReports(user)) return; // role gate before fetch
    try {
      const [scorecards, scarRows] = await Promise.all([
        fetchScorecards(), fetchScars(),
      ]);
      setCards(scorecards);
      setScars(scarRows);
      setLoadError(null);
    } catch (e: any) {
      setLoadError(safeErrorMessage(e));
      // Keep cards/scars null on failed first load — KPI zeros and
      // 'no suppliers / no SCARs' would be a fake empty state.
    }
  }, [user]);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  const onRefresh = useCallback(async () => {
    setRefreshing(true);
    try { await load(); } finally { setRefreshing(false); }
  }, [load]);

  if (!canViewSqmReports(user)) {
    return (
      <Screen>
        <Header subtitle={t('scorecard.subtitleDecided')} />
        <View style={{ padding: S.md }}>
          <FramedEmpty icon="analytics" title={t('scorecard.notAvailable')}
            hint={t('scorecard.notAvailableHint')} />
        </View>
      </Screen>
    );
  }

  const rows = cards ?? [];
  const counters = [
    { label: t('scorecard.vendors'), value: rows.length, color: '#FFFFFF' },
    {
      label: t('scorecard.tierAB'),
      value: rows.filter((c) => c.tier === 'A' || c.tier === 'B').length,
      color: '#DCFF00',
    },
    {
      label: t('scorecard.critical'),
      value: rows.filter((c) => c.tier === 'CRITICAL').length,
      color: '#FF7A70',
    },
    {
      label: t('scorecard.unrated'),
      value: rows.filter((c) => c.tier === 'UNRATED').length,
      color: '#B0B5B0',
    },
  ];
  const demo = rows.some((c) => c.config_is_demo);
  const disclaimer = rows.find((c) => c.disclaimer)?.disclaimer;

  return (
    <Screen>
      <Header subtitle={t('scorecard.subtitleDecided')} />
      <ScrollView
        refreshControl={(
          <RefreshControl refreshing={refreshing}
            onRefresh={onRefresh} tintColor={C.muted} />
        )}
        contentContainerStyle={{
          padding: S.md, paddingBottom: insets.bottom + S.lg,
        }}>
        {loadError ? (
          <ErrorBox message={loadError} onRetry={load} />
        ) : null}
        {cards === null ? (
          <><Skeleton /><Skeleton /></>
        ) : (
          <>
            {/* Obsidian tier hero — counts from fetched cards only. */}
            <View accessible
              accessibilityLabel={counters
                .map((c) => `${c.label.toLowerCase()} ${c.value}`)
                .join(', ') + (demo ? t('scorecard.demoThresholdsA11y') : '')}
              style={{
                backgroundColor: isDaylight ? '#121412' : '#171A17',
                borderWidth: 1,
                borderColor: isDaylight ? '#121412' : '#262B26',
                borderRadius: 16, padding: 14,
              }}>
              <View style={{
                flexDirection: 'row', alignItems: 'center', gap: 8,
              }}>
                <Text style={{
                  flex: 1, minWidth: 0, color: '#FFFFFF', fontFamily: FONT.heading,
                  ...text(15.5, 20),
                }}>{t('scorecard.vendorTiers')}</Text>
                {demo ? (
                  <View style={{
                    borderRadius: 999, borderWidth: 1,
                    borderColor: 'rgba(251,191,36,0.4)',
                    backgroundColor: 'rgba(251,191,36,0.14)',
                    paddingHorizontal: 9, paddingVertical: 3,
                  }}>
                    <Text style={{
                      color: '#FBBF24', fontFamily: FONT.mono,
                      letterSpacing: 0.6, ...text(10, 14),
                    }}>{t('scorecard.demoThresholds')}</Text>
                  </View>
                ) : null}
              </View>
              <View style={{ flexDirection: 'row', gap: 8, marginTop: 12 }}>
                {counters.map((c) => (
                  <View key={c.label} style={{
                    flex: 1, minWidth: 0, borderRadius: 10, borderWidth: 1,
                    borderColor: c.label === t('scorecard.critical') && c.value > 0
                      ? 'rgba(255,59,48,0.45)' : '#262B26',
                    backgroundColor: '#1A1E1A',
                    paddingHorizontal: 8, paddingVertical: 8,
                  }}>
                    <Text numberOfLines={1} style={{
                      color: '#9CA39C', fontFamily: FONT.mono,
                      letterSpacing: 0.6, ...text(9, 12),
                    }}>{c.label}</Text>
                    <Text style={{
                      color: c.color, fontFamily: FONT.heading,
                      fontVariant: ['tabular-nums'], ...text(17, 22),
                    }}>{c.value}</Text>
                  </View>
                ))}
              </View>
            </View>

            {/* DEMO: 1-line amber banner, tap expands the full
                disclaimer verbatim. Non-demo: plain strip as before. */}
            {demo ? (
              <Pressable accessibilityRole="button"
                accessibilityState={{ expanded: disclaimerExpanded }}
                accessibilityLabel={`${t('scorecard.demoThresholds')}. ${t('scorecard.noDataStrip')}${disclaimer ? `. ${disclaimer}` : ''}`}
                onPress={() => setDisclaimerExpanded((v) => !v)}
                style={({ pressed }) => ({
                  flexDirection: 'row', gap: 8, alignItems: 'flex-start',
                  backgroundColor: C.amberBg, borderWidth: 1,
                  borderColor: C.amber, borderRadius: 12,
                  paddingHorizontal: 11, paddingVertical: 9,
                  marginTop: 10, minHeight: 48,
                  opacity: pressed ? 0.85 : 1,
                })}>
                <Icon name="alertTriangle" size={15} color={C.amberDark} />
                <Text numberOfLines={disclaimerExpanded ? undefined : 1}
                  ellipsizeMode="tail"
                  style={{ flex: 1, minWidth: 0, color: C.amberDark, ...text(11.5, 16) }}>
                  {disclaimerExpanded
                    ? `${t('scorecard.demoThresholds')} · ${t('scorecard.noDataStrip')}${disclaimer ? ` · ${disclaimer}` : ''}`
                    : `${t('scorecard.demoThresholds')} · ${t('scorecard.noDataStripShort')}`}
                </Text>
                <View style={{
                  flexShrink: 0,
                  transform: [{ rotate: disclaimerExpanded ? '90deg' : '0deg' }],
                }}>
                  <Icon name="chevronRight" size={15} color={C.amberDark} />
                </View>
              </Pressable>
            ) : (
              <View style={{
                flexDirection: 'row', gap: 8, alignItems: 'flex-start',
                backgroundColor: C.card, borderWidth: 1,
                borderColor: C.border, borderRadius: 12,
                paddingHorizontal: 11, paddingVertical: 9,
                marginTop: 10,
              }}>
                <Icon name="info" size={15} color={C.muted} />
                <View style={{ flex: 1 }}>
                  <Text style={{ color: C.muted, ...text(11.5, 16) }}>
                    {t('scorecard.noDataStrip')}
                  </Text>
                  {disclaimer ? (
                    <Text style={{
                      color: C.muted, marginTop: 2, ...text(11, 15),
                    }}>{disclaimer}</Text>
                  ) : null}
                </View>
              </View>
            )}

            <SectionHeader title={t('scorecard.scorecards')} count={rows.length} />
            {rows.length === 0 ? (
              <FramedEmpty icon="analytics" title={t('scorecard.noSuppliers')}
                hint={t('scorecard.noSuppliersHint')} />
            ) : rows.map((c) => {
              const pill = tierPill(c.tier);
              const metrics = [
                { label: t('scorecard.metricAccept'), value: fmtMetric(c.acceptance_rate), tone: undefined as string | undefined },
                { label: t('scorecard.metricReject'), value: fmtMetric(c.rejection_rate), tone: undefined as string | undefined },
                { label: t('scorecard.metricPpm'), value: fmtPpm(c.defect_ppm), tone: ppmTone(c.defect_ppm, c.tier) },
                {
                  label: t('scorecard.metricScarOnTime'),
                  value: fmtMetric(c.on_time_scar_pct),
                  tone: undefined as string | undefined,
                },
              ];
              const scarLabel = t(openScarsKey(c.open_scars),
                { count: c.open_scars });
              const progress = ratingProgress(c.decided_lots, c.min_lots);
              const decidedLabel = t(decidedLotsKey(c.decided_lots),
                { count: c.decided_lots });
              const scoreText = c.score_label === 'No Data'
                ? t('scorecard.noData') : c.score_label;
              return (
                <Card key={c.supplier_id}
                  style={{
                    marginTop: S.sm, backgroundColor: C.card,
                    borderColor: c.tier === 'CRITICAL' ? C.ng : C.border,
                  }}>
                  <View style={{
                    flexDirection: 'row', alignItems: 'flex-start', gap: 8,
                  }}>
                    <View style={{ flex: 1, minWidth: 0 }}>
                      <View style={{
                        flexDirection: 'row', alignItems: 'center',
                        flexWrap: 'wrap', gap: 6,
                      }}>
                        <View style={{
                          borderRadius: 999, borderWidth: 1,
                          borderColor: C.border,
                          backgroundColor: C.surfaceMuted,
                          paddingHorizontal: 8, paddingVertical: 2,
                        }}>
                          <Text numberOfLines={1} style={{
                            color: C.muted, fontFamily: FONT.mono,
                            letterSpacing: 0.4, ...text(10.5, 14),
                          }}>{c.supplier_code}</Text>
                        </View>
                        {c.config_is_demo ? (
                          <View style={{
                            borderRadius: 999, borderWidth: 1,
                            borderColor: C.amber,
                            backgroundColor: C.amberBg,
                            paddingHorizontal: 7, paddingVertical: 2,
                          }}>
                            <Text numberOfLines={1} style={{
                              color: C.amberDark, fontFamily: FONT.mono,
                              letterSpacing: 0.6, ...text(9.5, 13),
                            }}>{t('scorecard.demoTag')}</Text>
                          </View>
                        ) : null}
                      </View>
                      <Text numberOfLines={2} style={{
                        color: C.text, fontFamily: FONT.heading,
                        fontWeight: '700', marginTop: 6, ...text(16, 21),
                      }}>{c.supplier_name}</Text>
                    </View>
                    <View accessible
                      accessibilityLabel={c.tier === 'UNRATED'
                        ? t('scorecard.tierUnrated')
                        : c.tier === 'CRITICAL'
                          ? t('scorecard.tierCritical')
                          : t('scorecard.tierLabel', { tier: c.tier })}
                      style={{
                        flexShrink: 0,
                        borderRadius: 999, borderWidth: 1,
                        borderColor: pill.border,
                        backgroundColor: pill.bg,
                        paddingHorizontal: 9, paddingVertical: 3,
                      }}>
                      <Text style={{
                        color: pill.fg, fontFamily: FONT.mono,
                        letterSpacing: 0.6, ...text(10.5, 14),
                      }}>{c.tier === 'A' || c.tier === 'B'
                        || c.tier === 'C'
                        ? t('scorecard.tierPill', { tier: c.tier })
                        : c.tier === 'CRITICAL'
                          ? t('scorecard.critical')
                          : t('scorecard.unrated')}</Text>
                    </View>
                  </View>
                  {/* Real min_lots rating progress — honest No Data
                      below the minimum, never a fake score. */}
                  <View accessible
                    accessibilityLabel={`${t('scorecard.ratingProgress', { score: scoreText })}. ${decidedLabel}${progress && progress.remaining > 0 ? `. ${t(moreLotsToRateKey(progress.remaining), { count: progress.remaining })}` : ''}`}
                    style={{
                      backgroundColor: C.surfaceMuted, borderWidth: 1,
                      borderColor: C.border, borderRadius: 10,
                      paddingHorizontal: 11, paddingVertical: 9,
                      marginTop: 10,
                    }}>
                    <View style={{
                      flexDirection: 'row', alignItems: 'center', gap: 8,
                    }}>
                      <Text numberOfLines={1} style={{
                        flex: 1, minWidth: 0, color: C.text,
                        ...text(12.5, 17),
                      }}>{t('scorecard.ratingProgress',
                        { score: scoreText })}</Text>
                      <Text numberOfLines={1} style={{
                        flexShrink: 0, color: C.muted,
                        fontFamily: FONT.mono,
                        fontVariant: ['tabular-nums'], ...text(11.5, 16),
                      }}>{progress && c.min_lots
                        ? t('scorecard.minLotsProgress',
                            { done: c.decided_lots, min: c.min_lots })
                        : decidedLabel}</Text>
                    </View>
                    {progress ? (
                      <View style={{
                        height: 5, borderRadius: 999, marginTop: 7,
                        backgroundColor: C.border, overflow: 'hidden',
                      }}>
                        <View style={{
                          height: 5, borderRadius: 999,
                          width: `${Math.round(progress.ratio * 100)}%`,
                          backgroundColor: c.tier === 'UNRATED'
                            || progress.remaining > 0
                            ? C.muted : pill.fg,
                        }} />
                      </View>
                    ) : null}
                    <View style={{
                      flexDirection: 'row', alignItems: 'center',
                      gap: 8, marginTop: 6,
                    }}>
                      <Text numberOfLines={1} style={{
                        flex: 1, minWidth: 0, color: C.muted,
                        fontVariant: ['tabular-nums'], ...text(11.5, 16),
                      }}>{decidedLabel}</Text>
                      {progress && progress.remaining > 0 ? (
                        <Text numberOfLines={1} style={{
                          flexShrink: 0, color: C.muted,
                          fontVariant: ['tabular-nums'],
                          ...text(11.5, 16),
                        }}>{t(moreLotsToRateKey(progress.remaining),
                          { count: progress.remaining })}</Text>
                      ) : null}
                    </View>
                  </View>
                  <View style={{
                    flexDirection: 'row', flexWrap: 'wrap',
                    gap: 8, marginTop: 10,
                  }}>
                    {metrics.map((m) => (
                      <View key={m.label} accessible
                        accessibilityLabel={`${m.label} ${m.value === 'No Data' ? t('scorecard.noData') : m.value}`}
                        style={{
                          flexBasis: '47%', flexGrow: 1, minWidth: 0,
                          borderRadius: 10, borderWidth: 1,
                          borderColor: C.border,
                          backgroundColor: C.surfaceMuted,
                          paddingHorizontal: 8, paddingVertical: 7,
                        }}>
                        <Text numberOfLines={1} style={{
                          color: C.muted, fontFamily: FONT.mono,
                          letterSpacing: 0.4, ...text(9, 12),
                        }}>{m.label}</Text>
                        <Text numberOfLines={1} style={{
                          color: m.tone ?? (m.value === 'No Data'
                            ? C.muted : C.text),
                          fontFamily: FONT.heading,
                          fontVariant: ['tabular-nums'],
                          ...text(13.5, 18),
                        }}>{m.value === 'No Data'
                            ? t('scorecard.noData') : m.value}</Text>
                      </View>
                    ))}
                  </View>
                  <View style={{
                    flexDirection: 'row', alignItems: 'center',
                    flexWrap: 'wrap', gap: 8, marginTop: 10,
                    borderTopWidth: 1, borderTopColor: C.border,
                    paddingTop: 10,
                  }}>
                    {c.open_scars > 0 ? (
                      <View accessible accessibilityLabel={scarLabel} style={{
                        flexDirection: 'row', alignItems: 'center', gap: 5,
                        flexShrink: 0, borderRadius: 999, borderWidth: 1,
                        borderColor: C.amber, backgroundColor: C.amberBg,
                        paddingHorizontal: 9, paddingVertical: 3,
                      }}>
                        <Icon name="alertTriangle" size={12} color={C.amberDark} />
                        <Text numberOfLines={1} style={{
                          color: C.amberDark, fontFamily: FONT.mono,
                          letterSpacing: 0.4, fontVariant: ['tabular-nums'],
                          ...text(11, 15),
                        }}>{scarLabel}</Text>
                      </View>
                    ) : (
                      <View style={{
                        flexDirection: 'row', alignItems: 'center', gap: 6,
                      }}>
                        <View style={{
                          width: 7, height: 7, borderRadius: 999,
                          backgroundColor: C.ok,
                        }} />
                        <Text style={{
                          color: C.muted,
                          fontVariant: ['tabular-nums'], ...text(13, 18),
                        }}>{scarLabel}</Text>
                      </View>
                    )}
                    {c.overdue_scars > 0 ? (
                      <Text style={{ color: C.ngDark, ...text(13, 18) }}>
                        {t('scorecard.overdueSuffix',
                          { count: c.overdue_scars }).trim()}
                      </Text>
                    ) : null}
                    {progress && c.min_lots ? (
                      <Text numberOfLines={1} style={{
                        marginLeft: 'auto', color: C.muted,
                        fontFamily: FONT.mono,
                        fontVariant: ['tabular-nums'], ...text(10.5, 15),
                      }}>{t('scorecard.minDecidedLots',
                        { min: c.min_lots })}</Text>
                    ) : null}
                  </View>
                </Card>
              );
            })}

            <SectionHeader title={t('scorecard.scars')} marginTop={16}
              count={scars ? scars.length : '—'} />
            {scars === null ? <Skeleton /> : scars.length === 0 ? (
              <FramedEmpty icon="clipboard" title={t('scorecard.noScars')}
                hint={t('scorecard.noScarsHint')} />
            ) : scars.map((s) => (
              <Card key={s.id}
                style={{
                  marginTop: S.sm, backgroundColor: C.card,
                  borderColor: s.supplier_response_overdue
                    ? C.ng : C.border,
                }}>
                <Text style={{
                  color: C.text, fontFamily: FONT.heading,
                  fontWeight: '700', ...text(15, 20),
                }}>
                  {s.ncr_number} · {s.status}
                  {s.reopened_count > 0
                    ? t('scorecard.scarReopened',
                        { count: s.reopened_count }) : ''}
                </Text>
                <Text style={{
                  color: C.muted, marginTop: 4, ...text(13, 18),
                }}>
                  {s.supplier_code ?? '—'} ·{' '}
                  {t('scorecard.scarLot',
                    { lot: s.internal_lot_code ?? '—' })} ·{' '}
                  {s.defect_category ?? '—'}
                </Text>
                <Text style={{
                  color: s.supplier_response_overdue ? C.ngDark : C.muted,
                  marginTop: 2, ...text(13, 18),
                }}>
                  {t('scorecard.scarEffectiveness', {
                    discipline: s.scar_discipline ?? '—', severity: s.severity ?? '—',
                    done: s.effectiveness_clean_lots_count,
                    required: s.effectiveness_clean_lots_required ?? 3,
                    status: s.effectiveness_status ?? '—' })}
                  {s.supplier_response_overdue
                    ? t('scorecard.responseOverdue') : ''}
                </Text>
              </Card>
            ))}
            <View style={{
              flexDirection: 'row', gap: 8, alignItems: 'flex-start',
              backgroundColor: C.card, borderWidth: 1,
              borderColor: C.border, borderRadius: 12,
              paddingHorizontal: 11, paddingVertical: 9,
              marginTop: 14,
            }}>
              <Icon name="info" size={15} color={C.muted} />
              <Text style={{ flex: 1, minWidth: 0, color: C.muted,
                ...text(12, 16) }}>
                {t('scorecard.webManageStrip')}
              </Text>
            </View>
            <View style={{ marginTop: 8 }}>
              <GhostButton size="small" title={t('scorecard.refresh')}
                icon="sync" onPress={onRefresh} />
            </View>
          </>
        )}
      </ScrollView>
    </Screen>
  );
}
