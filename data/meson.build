fs = import('fs')

# The desktop file and metainfo get the translations from po/ merged in.
i18n.merge_file(
  input: 'io.github.albertflindt.Vibemapp.desktop',
  output: 'io.github.albertflindt.Vibemapp.desktop',
  type: 'desktop',
  po_dir: '../po',
  install: true,
  install_dir: datadir / 'applications',
)

i18n.merge_file(
  input: 'io.github.albertflindt.Vibemapp.metainfo.xml',
  output: 'io.github.albertflindt.Vibemapp.metainfo.xml',
  po_dir: '../po',
  install: true,
  install_dir: datadir / 'metainfo',
)

install_data('io.github.albertflindt.Vibemapp.gschema.xml',
  install_dir: datadir / 'glib-2.0' / 'schemas',
)

# Smart Layers on GNOME: the Shell extension that reports the focused window.
install_subdir('gnome-shell/vibemapp@albertflindt.github.io',
  install_dir: datadir / 'gnome-shell' / 'extensions',
)

install_subdir('icons/hicolor',
  install_dir: datadir / 'icons',
)

desktop_validate = find_program('desktop-file-validate', required: false)
if desktop_validate.found()
  test('Validate desktop file', desktop_validate,
    args: [files('io.github.albertflindt.Vibemapp.desktop')])
endif

appstreamcli = find_program('appstreamcli', required: false)
if appstreamcli.found()
  test('Validate metainfo', appstreamcli,
    args: ['validate', '--no-net', '--explain',
           files('io.github.albertflindt.Vibemapp.metainfo.xml')])
endif

compile_schemas = find_program('glib-compile-schemas', required: false)
if compile_schemas.found()
  test('Validate schema', compile_schemas,
    args: ['--strict', '--dry-run', meson.current_source_dir()])
endif

# udev rules are owned by the backend (data/udev/).
if fs.exists('udev/meson.build')
  subdir('udev')
elif fs.exists('udev/50-zsa.rules')
  install_data('udev/50-zsa.rules',
    install_dir: get_option('prefix') / 'lib' / 'udev' / 'rules.d',
  )
endif
